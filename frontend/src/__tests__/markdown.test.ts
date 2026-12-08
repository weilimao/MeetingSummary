import { describe, expect, it } from "vitest";
import { markdownToPlainText, renderMarkdownToHtml } from "../utils/markdown";

describe("markdown renderer", () => {
  it("renders headings, lists, task items, tables, code blocks, timestamps, and blocks XSS", () => {
    const sample = [
      "## 1. 核心议题与关键细节",
      "",
      "**性质说明**：包含 `inline_code`、*斜体*、~~旧方案~~ 与 [文档](https://example.com/doc) [00:12:34]。",
      "",
      "> 引用背景说明",
      "",
      "- 一级要点",
      "  - 二级要点",
      "- [x] 已完成事项",
      "- [ ] 待办事项",
      "",
      "| 角色 | 任务 | 状态 |",
      "| :--- | :---: | ---: |",
      "| 张工 | 接口联调 | 完成 |",
      "",
      "```python",
      "print('<safe>')",
      "```",
      "",
      "---",
      "",
      "<script>alert(1)</script> [恶意](javascript:alert(2))",
    ].join("\n");

    const html = renderMarkdownToHtml(sample);
    expect(html).toMatch(/<h2 class="md-h md-h2">1\. 核心议题与关键细节<\/h2>/);
    expect(html).toMatch(/<strong>性质说明<\/strong>/);
    expect(html).toMatch(/<code class="md-inline-code">inline_code<\/code>/);
    expect(html).toMatch(/<em>斜体<\/em>/);
    expect(html).toMatch(/<del>旧方案<\/del>/);
    expect(html).toMatch(/<a class="md-link" href="https:\/\/example\.com\/doc"/);
    expect(html).toMatch(/<span class="md-ts">\[00:12:34\]<\/span>/);
    expect(html).toMatch(/<blockquote class="md-blockquote">/);
    expect(html).toMatch(/<ul class="md-list">.*<ul class="md-list">/s);
    expect(html).toMatch(/<li class="md-task-item"><input type="checkbox" disabled checked \/>/);
    expect(html).toMatch(/<table class="md-table">.*<th style="text-align:center">任务<\/th>/s);
    expect(html).toMatch(/<pre class="md-pre"><code>print\(&#39;&lt;safe&gt;&#39;\)<\/code><\/pre>/);
    expect(html).toMatch(/<hr class="md-hr" \/>/);

    // XSS protection
    expect(html).not.toContain("<script>");
    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).not.toContain('href="javascript:');
  });

  it("handles unclosed code fences during streaming and converts to plain text", () => {
    const streaming = renderMarkdownToHtml('## Title\n```json\n{"a": 1}');
    expect(streaming).toMatch(/<div class="md-code-lang">json<\/div>/);
    expect(streaming).toMatch(/<pre class="md-pre"><code>\{&quot;a&quot;: 1\}<\/code><\/pre>/);

    const plain = markdownToPlainText("## 标题\n- **加粗**内容 [链接](https://a.com)");
    expect(plain).not.toContain("##");
    expect(plain).not.toContain("**");
    expect(plain).toContain("加粗内容");
  });
});
