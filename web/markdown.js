(function (root) {
  "use strict";

  function escapeHtml(text) {
    return String(text ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function isSafeUrl(url) {
    const trimmed = String(url ?? "").trim();
    if (!trimmed) return false;
    if (trimmed.startsWith("#") || trimmed.startsWith("/")) return true;
    try {
      const parsed = new URL(trimmed, "https://example.invalid");
      return ["http:", "https:", "mailto:"].includes(parsed.protocol);
    } catch (_err) {
      return false;
    }
  }

  function renderInline(rawText) {
    const text = String(rawText ?? "");
    const tokens = [];
    const stash = (html) => {
      const key = `\u0000TOK${tokens.length}\u0000`;
      tokens.push(html);
      return key;
    };

    // 1. Protect inline code spans first so inner symbols are not parsed as Markdown.
    let work = text.replace(/`([^`\n]+)`/g, (_m, code) =>
      stash(`<code class="md-inline-code">${escapeHtml(code)}</code>`)
    );

    // 2. Protect Markdown links [label](url) with strict protocol validation.
    work = work.replace(/\[([^\]]+)\]\(([^)\s]+(?:\s+"[^"]*")?)\)/g, (full, label, rawTarget) => {
      const urlPart = rawTarget.replace(/\s+"[^"]*"$/, "").trim();
      if (!isSafeUrl(urlPart)) {
        return escapeHtml(full);
      }
      const safeHref = escapeHtml(urlPart);
      const renderedLabel = formatBasicInline(escapeHtml(label));
      return stash(
        `<a class="md-link" href="${safeHref}" target="_blank" rel="noopener noreferrer">${renderedLabel}</a>`
      );
    });

    // 3. Escape remaining HTML characters before applying inline formatting.
    work = escapeHtml(work);

    // 4. Highlight meeting timestamp anchors like [00:12:34].
    work = work.replace(/\[(\d{2}:\d{2}:\d{2})\]/g, '<span class="md-ts">[$1]</span>');

    // 5. Apply bold / italic / strikethrough formatting.
    work = formatBasicInline(work);

    // 6. Restore stashed inline code and links.
    return work.replace(/\u0000TOK(\d+)\u0000/g, (_m, idx) => tokens[Number(idx)] ?? "");
  }

  function formatBasicInline(escaped) {
    return escaped
      .replace(/\*\*\*([^*\n]+?)\*\*\*/g, "<strong><em>$1</em></strong>")
      .replace(/\*\*([^*\n]+?)\*\*/g, "<strong>$1</strong>")
      .replace(/__([^_\n]+?)__/g, "<strong>$1</strong>")
      .replace(/~~([^~\n]+?)~~/g, "<del>$1</del>")
      .replace(/(^|[^\w*])\*([^*\n]+?)\*(?!\*)/g, "$1<em>$2</em>");
  }

  function splitTableRow(line) {
    let trimmed = line.trim();
    if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
    if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
    return trimmed.split("|").map((cell) => cell.trim());
  }

  function parseTableAlignment(separatorLine) {
    const cells = splitTableRow(separatorLine);
    if (cells.length === 0) return null;
    const valid = cells.every((c) => /^:?-{2,}:?$/.test(c));
    if (!valid) return null;
    return cells.map((c) => {
      if (c.startsWith(":") && c.endsWith(":")) return "center";
      if (c.endsWith(":")) return "right";
      return "left";
    });
  }

  function isBlockStart(lines, index) {
    const line = lines[index];
    if (/^\s*```/.test(line)) return true;
    if (/^\s*(?:[-*_])(?:\s*[-*_]){2,}\s*$/.test(line)) return true;
    if (/^\s*#{1,6}\s+/.test(line)) return true;
    if (/^\s*>\s?/.test(line)) return true;
    if (/^\s*(?:[-*+]|\d+[.)])\s+/.test(line)) return true;
    if (
      index + 1 < lines.length &&
      line.includes("|") &&
      parseTableAlignment(lines[index + 1]) !== null
    ) {
      return true;
    }
    return false;
  }

  function parseListBlock(lines, startIndex) {
    const listLineRe = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
    const firstMatch = lines[startIndex].match(listLineRe);
    const baseIndent = firstMatch[1].length;
    const isOrdered = /\d+[.)]/.test(firstMatch[2]);
    const tag = isOrdered ? "ol" : "ul";
    const items = [];
    let i = startIndex;

    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) {
        // Allow single blank line only if next non-empty line continues same-indent list.
        if (i + 1 < lines.length && listLineRe.test(lines[i + 1])) {
          const nextMatch = lines[i + 1].match(listLineRe);
          if (nextMatch[1].length >= baseIndent) {
            i += 1;
            continue;
          }
        }
        break;
      }

      const match = line.match(listLineRe);
      if (!match) break;

      const indent = match[1].length;
      const itemOrdered = /\d+[.)]/.test(match[2]);
      if (indent < baseIndent) break;
      if (indent === baseIndent && itemOrdered !== isOrdered) break;

      if (indent > baseIndent) {
        const nested = parseListBlock(lines, i);
        if (items.length > 0) {
          items[items.length - 1] += nested.html;
        } else {
          items.push(nested.html);
        }
        i = nested.nextIndex;
        continue;
      }

      let content = match[3];
      let itemHtml = "";
      const taskMatch = content.match(/^\[( |x|X)\]\s+(.*)$/);
      if (taskMatch) {
        const checked = taskMatch[1].toLowerCase() === "x";
        itemHtml = `<li class="md-task-item"><input type="checkbox" disabled${checked ? " checked" : ""} /><span>${renderInline(taskMatch[2])}</span>`;
      } else {
        itemHtml = `<li>${renderInline(content)}`;
      }
      i += 1;

      // Collect continuation lines indented further than baseIndent that are not new list items.
      while (i < lines.length && lines[i].trim() && !listLineRe.test(lines[i]) && !isBlockStart(lines, i)) {
        const contIndent = (lines[i].match(/^(\s*)/) || ["", ""])[1].length;
        if (contIndent <= baseIndent) break;
        itemHtml += `<br />${renderInline(lines[i].trim())}`;
        i += 1;
      }

      // Check for nested sub-list immediately following this item.
      while (i < lines.length && listLineRe.test(lines[i])) {
        const nextMatch = lines[i].match(listLineRe);
        if (nextMatch[1].length <= baseIndent) break;
        const nested = parseListBlock(lines, i);
        itemHtml += nested.html;
        i = nested.nextIndex;
      }

      items.push(`${itemHtml}</li>`);
    }

    return {
      html: `<${tag} class="md-list">${items.join("")}</${tag}>`,
      nextIndex: i,
    };
  }

  function renderBlocks(lines) {
    const out = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];

      if (!line.trim()) {
        i += 1;
        continue;
      }

      // Fenced code block (supports unclosed fence while streaming)
      const fenceMatch = line.match(/^\s*```([A-Za-z0-9_+-]*)\s*$/);
      if (fenceMatch) {
        const lang = fenceMatch[1] || "";
        const codeLines = [];
        i += 1;
        while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) {
          codeLines.push(lines[i]);
          i += 1;
        }
        if (i < lines.length && /^\s*```\s*$/.test(lines[i])) {
          i += 1;
        }
        const langBadge = lang ? `<div class="md-code-lang">${escapeHtml(lang)}</div>` : "";
        out.push(
          `<div class="md-code-block">${langBadge}<pre class="md-pre"><code>${escapeHtml(
            codeLines.join("\n")
          )}</code></pre></div>`
        );
        continue;
      }

      // Horizontal rule
      if (/^\s*(?:[-*_])(?:\s*[-*_]){2,}\s*$/.test(line)) {
        out.push('<hr class="md-hr" />');
        i += 1;
        continue;
      }

      // ATX Heading
      const headingMatch = line.match(/^\s*(#{1,6})\s+(.+?)\s*#*$/);
      if (headingMatch) {
        const level = headingMatch[1].length;
        out.push(`<h${level} class="md-h md-h${level}">${renderInline(headingMatch[2])}</h${level}>`);
        i += 1;
        continue;
      }

      // GFM Table
      if (i + 1 < lines.length && line.includes("|")) {
        const alignments = parseTableAlignment(lines[i + 1]);
        if (alignments) {
          const headers = splitTableRow(line);
          const colCount = Math.max(headers.length, alignments.length);
          const thCells = Array.from({ length: colCount }, (_v, idx) => {
            const align = alignments[idx] || "left";
            return `<th style="text-align:${align}">${renderInline(headers[idx] || "")}</th>`;
          }).join("");

          const bodyRows = [];
          i += 2;
          while (i < lines.length && lines[i].trim() && lines[i].includes("|") && !isBlockStart(lines, i)) {
            const rowCells = splitTableRow(lines[i]);
            const tds = Array.from({ length: colCount }, (_v, idx) => {
              const align = alignments[idx] || "left";
              return `<td style="text-align:${align}">${renderInline(rowCells[idx] || "")}</td>`;
            }).join("");
            bodyRows.push(`<tr>${tds}</tr>`);
            i += 1;
          }

          out.push(
            `<div class="md-table-wrap"><table class="md-table"><thead><tr>${thCells}</tr></thead><tbody>${bodyRows.join(
              ""
            )}</tbody></table></div>`
          );
          continue;
        }
      }

      // Blockquote
      if (/^\s*>\s?/.test(line)) {
        const quoteLines = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
          quoteLines.push(lines[i].replace(/^\s*>\s?/, ""));
          i += 1;
        }
        out.push(`<blockquote class="md-blockquote">${renderBlocks(quoteLines)}</blockquote>`);
        continue;
      }

      // Ordered / Unordered / Task List
      if (/^\s*(?:[-*+]|\d+[.)])\s+/.test(line)) {
        const parsedList = parseListBlock(lines, i);
        out.push(parsedList.html);
        i = parsedList.nextIndex;
        continue;
      }

      // Paragraph
      const paraLines = [];
      while (i < lines.length && lines[i].trim() && !isBlockStart(lines, i)) {
        paraLines.push(renderInline(lines[i].trimEnd()));
        i += 1;
      }
      if (paraLines.length > 0) {
        out.push(`<p class="md-p">${paraLines.join("<br />")}</p>`);
      } else {
        i += 1;
      }
    }

    return out.join("");
  }

  function renderMarkdownToHtml(markdown) {
    const normalized = String(markdown ?? "").replace(/\r\n?/g, "\n").trim();
    if (!normalized) return "";
    return renderBlocks(normalized.split("\n"));
  }

  function markdownToPlainText(markdown) {
    return String(markdown ?? "")
      .replace(/\r\n?/g, "\n")
      .replace(/```[A-Za-z0-9_+-]*\n?/g, "")
      .replace(/^#{1,6}\s+/gm, "")
      .replace(/^>\s?/gm, "")
      .replace(/!\[([^\]]*)\]\([^)]+\)/g, "$1")
      .replace(/\[([^\]]+)\]\(([^)]+)\)/g, "$1 ($2)")
      .replace(/(\*\*\*|\*\*|__|~~|`)/g, "")
      .replace(/(^|\s)\*([^*\n]+)\*/g, "$1$2")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  }

  const api = {
    escapeHtml,
    isSafeUrl,
    renderInline,
    renderMarkdownToHtml,
    markdownToPlainText,
  };

  root.MarkdownRenderer = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
