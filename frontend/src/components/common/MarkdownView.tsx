import { useMemo } from "react";
import type { SummaryViewMode } from "../../types/meeting";
import { renderMarkdownToHtml } from "../../utils/markdown";

interface MarkdownViewProps {
  markdown: string;
  viewMode?: SummaryViewMode;
  className?: string;
}

export function MarkdownView({
  markdown,
  viewMode = "rendered",
  className = "",
}: MarkdownViewProps) {
  const html = useMemo(
    () => (viewMode === "rendered" ? renderMarkdownToHtml(markdown) : ""),
    [markdown, viewMode],
  );

  if (viewMode === "raw") {
    return <pre className={`markdown-raw ${className}`.trim()}>{markdown}</pre>;
  }

  return (
    <div
      className={`markdown-body ${className}`.trim()}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
