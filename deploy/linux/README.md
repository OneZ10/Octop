# Octop Linux 部署包

单机 Linux 生产部署：Octop + PostgreSQL（pgvector）同机 Docker Compose。

| 文件 | 用途 |
|---|---|
| `docker-compose.linux.yml` | 独立 compose（不依赖 `-f` 叠加），Octop 连同网络内 postgres |
| `.env.example` | 必填变量模板；复制为 `.env` |
| `RUNBOOK.md` | 构建 → 传输 → 配置 → 启动 → 验证 → 迁移 → 运维 |

与 `deploy/docker/` 的关系：复用上游 Dockerfile 与 `postgres/init-vector.sql`，不复制、不修改上游 compose。
