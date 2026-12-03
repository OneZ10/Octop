/**
 * Split a ChatBI answer stream into reasoning and answer body.
 *
 * The upstream platform streams its middle-process prefix (intent detection,
 * knowledge retrieval, reference files …) and then a closing `</think>`
 * before the final answer. It never sends the opening `<think>`, so the
 * buffer is *reasoning* until that closing tag arrives — treating it as answer
 * text would paint the prefix into the reply bubble, where the collapsed
 * thinking fold does not hide it.
 */
export function splitChatbiStream(raw: string): {
  think: string;
  answer: string;
} {
  const marker = "</think>";
  const close = raw.indexOf(marker);
  if (close >= 0) {
    return {
      think: raw.slice(0, close).replace(/^<think>/, ""),
      answer: raw.slice(close + marker.length),
    };
  }
  return { think: raw.replace(/^<think>/, ""), answer: "" };
}

/**
 * Settle a finished ChatBI stream. A reply that never sent `</think>` has no
 * reasoning prefix at all, so its whole buffer is the answer — keeping it in
 * the thinking fold would hide the entire reply behind the collapse toggle.
 */
export function finalizeChatbiStream(raw: string): {
  think: string;
  answer: string;
} {
  if (raw.includes("</think>")) return splitChatbiStream(raw);
  return { think: "", answer: raw };
}
