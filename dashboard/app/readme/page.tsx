import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { Marked, type Tokens } from "marked";
import type { Metadata } from "next";
import { Mark } from "@/components/Mark";
import "./readme.css";

export const metadata: Metadata = { title: "Dwarpal documentation", description: "What Dwarpal does, how to run it, how it works, its results and its limits." };

const REPO = "https://github.com/Suyash2527/Dwarpal/blob/main/";

// GitHub draws the README's Mermaid chart. This is the same chart without a large script.
const FLOW = `<figure class="callpath" aria-label="How a call moves through Dwarpal">
<div class="step"><b>AI agent</b><span>makes an MCP call</span></div>
<div class="gate"><b>Dwarpal</b><ol><li>Does the tool still match its pin?</li><li>Label every value: where from, who may see it</li><li>Ask the Rego policy</li></ol></div>
<ul><li><b>Allow</b><span>The tool runs in a sandbox, with a 30 second one-use token</span></li><li data-hold><b>Hold</b><span>A person decides, with a passkey</span></li><li data-block><b>Block</b><span>Refused, with the reason</span></li></ul>
<figcaption>Every step goes into the signed, hash-chained audit log.</figcaption></figure>`;

const slug = (s: string) => s.toLowerCase().replace(/<[^>]+>/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const escape = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

function render() {
  const source = readFileSync(join(process.cwd(), "..", "README.md"), "utf8").replace(/\r\n/g, "\n");
  const toc: { id: string; text: string }[] = [];
  const md = new Marked({
    renderer: {
      heading({ tokens, depth }: Tokens.Heading) {
        const text = this.parser.parseInline(tokens), id = slug(text);
        if (depth === 2) toc.push({ id, text });
        return `<h${depth} id="${id}">${text}</h${depth}>`;
      },
      link({ href, tokens }: Tokens.Link) {
        return `<a href="${/^https?:/.test(href) ? href : REPO + href}">${this.parser.parseInline(tokens)}</a>`;
      },
      image({ href, text }: Tokens.Image) {
        return `<img src="${href.replace(/^docs\//, "/img/")}" alt="${escape(text)}" loading="lazy">`;
      },
      code({ text, lang }: Tokens.Code) {
        return lang === "mermaid" ? FLOW : `<pre tabindex="0"><code>${escape(text)}</code></pre>`;
      },
    },
  });
  const html = (md.parse(source, { async: false }) as string).replace(/<table>/g, '<div class="wide" tabindex="0"><table>').replace(/<\/table>/g, "</table></div>");
  return { html, toc, hash: createHash("sha256").update(source).digest("hex") };
}

export default function Readme() {
  const { html, toc, hash } = render();
  return (
    <>
      <header className="top">
        <a className="brand" href="/" aria-label="Dwarpal, go to the live demo"><Mark /><span className="brand-name">Dwarpal</span></a>
        <nav aria-label="Pages"><a href="/">Live demo</a><a href="/readme" aria-current="page">Docs</a></nav>
      </header>
      <main className="readme" data-source={hash}>
        <nav aria-label="On this page">{toc.map((t) => <a key={t.id} href={`#${t.id}`} dangerouslySetInnerHTML={{ __html: t.text }} />)}</nav>
        <article dangerouslySetInnerHTML={{ __html: html }} />
      </main>
    </>
  );
}
