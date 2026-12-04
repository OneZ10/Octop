# Octop Linux 单机部署清单（Docker Compose）

适用场景：一台 Linux 服务器，Octop 与 PostgreSQL 都跑在 Docker 里，数据落在宿主机目录。
镜像不在服务器上构建：本机构建后 `docker save` → 传输 → `docker load`（无需任何 registry 权限）。

## 0. 前置信息（部署前向服务器管理员确认）

| 项 | 命令 | 要求 |
|---|---|---|
| 架构 | `uname -m` | x86_64 或 arm64；**必须与本机构建架构一致**，否则本机 build 的镜像不可用 |
| Docker | `docker version` | ≥ 20.10，含 compose v2（`docker compose version`） |
| 磁盘 | `df -h /var/lib/docker /opt` | 镜像约 4–6 GB（full），数据目录另留 ≥ 20 GB |
| 内存 | `free -g` | ≥ 4 GB |
| 端口 | `ss -lntp | grep 8088` | 对外端口未被占用 |

架构不一致时改为在服务器上构建：`git clone` 后 `bash deploy/docker/docker_build.sh`，或用 GHCR 镜像（需要 `write:packages`）。

## 1. 本机构建镜像（Windows，Docker Desktop）

```bash
cd <repo>
docker build -f deploy/docker/Dockerfile -t octop:latest .
docker save octop:latest | gzip > octop.tar.gz
```

服务器在中国大陆时加镜像加速 build-arg（见 Dockerfile 头部注释）。
内存 < 4 GB 的构建机加 `--build-arg NODE_MAX_OLD_SPACE_SIZE=1024`。

## 2. 传输并导入

```bash
scp octop.tar.gz deploy/linux/ user@server:/opt/octop/
ssh user@server
cd /opt/octop && gunzip -c octop.tar.gz | docker load
```

## 3. 配置

```bash
mkdir -p /opt/octop/deploy && cp -r deploy/linux /opt/octop/deploy/
cd /opt/octop/deploy/linux
cp .env.example .env
# 同时需要 postgres 初始化脚本（compose 以 ../docker/postgres 相对路径挂载）
mkdir -p ../docker && cp <repo>/deploy/docker/postgres/init-vector.sql ../docker/postgres/
```

编辑 `.env`：
- `OCTOP_DEFAULT_PASSWORD`：管理员初始密码（≥8 位、含字母和数字）。
- `OCTOP_PG_PASSWORD`：数据库密码，用强随机值。
- `OCTOP_DATA`：宿主机数据目录，默认 `/opt/octop/data`。
- `OCTOP_PORT`：对外端口。
- `OPENAI_API_KEY` / `DASHSCOPE_API_KEY`：可留空，启动后在 Dashboard 配置。

```bash
chmod 600 .env
mkdir -p "$OCTOP_DATA"
```

## 4. 启动

```bash
cd /opt/octop/deploy/linux
docker compose -f docker-compose.linux.yml up -d
docker compose -f docker-compose.linux.yml ps
```

## 5. 验证

```bash
# 1) 健康检查：期望 {"ok":true,"db":true,...}
curl -s http://127.0.0.1:8088/api/health

# 2) 容器状态：两个都是 Up (healthy)
docker compose -f docker-compose.linux.yml ps

# 3) schema 版本（与本机生产一致）
docker exec octop-postgres psql -U octop -d octop -c "select value from settings where key='_schema_version'"

# 4) 首页可访问
curl -sI http://127.0.0.1:8088/ | head -1
```

浏览器打开 `http://<server>:8088`，用 `.env` 里的管理员账号登录，确认 Agent 列表、模型配置页可打开。

## 6. 迁移本机现有数据（可选）

本机现有库是 PostgreSQL，可直接 pg_dump → psql 恢复：

```bash
# 本机（Docker Desktop）
docker exec octop-postgres pg_dump -U octop -d octop -Fc -f /tmp/octop.dump
docker cp octop-postgres:/tmp/octop.dump .
scp octop.dump user@server:/tmp/

# 服务器（先停 Octop，避免写入竞争）
docker stop octop
docker cp /tmp/octop.dump octop-postgres:/tmp/
docker exec octop-postgres pg_restore -U octop -d octop --clean --if-exists /tmp/octop.dump
docker start octop
```

Agent 工作区文件（本机 `C:/Users/<user>/.octop/users/<name>/`）需另行 rsync 到服务器 `$OCTOP_DATA/users/`，
且 agent 配置里的 `workspace_dir`/`root_dir` 是本机绝对路径，迁移后要在 Dashboard 逐个改正，或用
`octop admin migrate-workspaces --per-user-root <path>`（先 dry-run）。

## 7. 运维

```bash
docker compose -f docker-compose.linux.yml logs -f octop      # 看日志
docker compose -f docker-compose.linux.yml pull && docker compose -f docker-compose.linux.yml up -d   # 升级镜像
docker exec octop-postgres pg_dump -U octop -d octop -Fc > backup-$(date +%F).dump                      # 备份
```

- 数据库卷：`octop_pgdata`（compose 管理）。
- Octop 数据：`$OCTOP_DATA`（含 users/、agents/、config.json、octop-login.txt）。
- 升级前先备份 dump 与 `$OCTOP_DATA`；schema 迁移在启动时自动执行，不可回滚到旧镜像，回退需恢复备份。

## 8. 可选：前置 Nginx + HTTPS

```nginx
server {
    listen 80;
    server_name octop.example.com;
    location / {
        proxy_pass http://127.0.0.1:8088;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;   # SSE / WebSocket
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_read_timeout 3600s;                 # 长连接
        client_max_body_size 100m;                # 附件上传
    }
}
```

HTTPS 用 certbot：`certbot --nginx -d octop.example.com`。启用后把 `OCTOP_PORT` 改为只监听 `127.0.0.1:8088:8088`。
