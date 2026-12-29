import { copyText } from "./clipboard";
import { memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

// Raw HTML is not rendered, and remote images are dropped so replies can't phone home.
function Markdown({ text }: { text: string }) {
  return (
    <div className="md">
      <ReactMarkdown remarkPlugins={[remarkGfm]}
        components={{ pre: ({ node: _, ...props }) => <div className="code">
          <button className="copy" onClick={(e) => copyText(e.currentTarget.nextElementSibling?.textContent ?? "")}>Copy code</button>
          <pre {...props} />
        </div>,
          img: ({ node: _, src, alt }) => src?.startsWith("/api/image?") ? <img src={src} alt={alt} loading="lazy" /> : null,
          a: ({ node: _, ...props }) => <a {...props} target="_blank" rel="noreferrer" /> }}>
        {text}
      </ReactMarkdown>
    </div>
  );
}

// Skips re-parsing finished messages while a new reply streams in.
export default memo(Markdown);
