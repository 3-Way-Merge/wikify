// 위키 본문(body_md) 렌더러. 본문은 수집한 웹 문서에서 왔으므로 원시 HTML은 그리지 않는다(html: false).
import MarkdownIt from "markdown-it";

const md = new MarkdownIt({ html: false, linkify: false });
const escape = md.utils.escapeHtml;

// backend/wiki/compiler/links.py의 LINK와 같은 형식
const WIKI_LINK = /^\[\[([a-z0-9]+(?:-[a-z0-9]+)*)(?:\|([^[\]|\n]+))?\]\]/;
const WIKI_LINKS = new RegExp(WIKI_LINK.source.slice(1), "g");
// 표 행에서는 [[slug|제목]]의 |가 셀 구분자로 잘린다. \|로 바꿔 두면 표 분리기가 \를 지우고 inline에 넘긴다
const TABLE_ROW = /^[ \t]*\|.*$/gm;
const escapeTableLinks = (body) =>
  body.replace(TABLE_ROW, (row) => row.replace(WIKI_LINKS, (link) => link.replace("|", "\\|")));
// backend/wiki/sentences.py의 MARKER와 같은 규칙. 앞 글자([ ] \)는 규칙 안에서 따로 본다
const MARKER = /^\[\^(\d+)\](?![(\]:])/;

md.inline.ruler.before("link", "wiki_ref", (state, silent) => {
  if (state.src[state.pos] !== "[") return false;
  const rest = state.src.slice(state.pos, state.posMax);
  const link = WIKI_LINK.exec(rest);
  const marker = !link && !/[[\]\\]/.test(state.src[state.pos - 1] || "") && MARKER.exec(rest);
  const match = link || marker;
  if (!match) return false;
  if (!silent) {
    const token = state.push(link ? "wiki_link" : "wiki_cite", "", 0);
    token.meta = link ? { slug: link[1], label: link[2] } : { n: Number(marker[1]) };
  }
  state.pos += match[0].length;
  return true;
});

// 없는 문서로 가는 링크는 표시제목만 남긴다 (백엔드 link_titles와 같은 처리)
md.renderer.rules.wiki_link = (tokens, idx, _options, env) => {
  const { slug, label } = tokens[idx].meta;
  const page = env.pages[slug];
  const text = escape(label || page?.title || slug);
  return page ? `<a href="/wiki/${escape(slug)}" data-doc="${escape(slug)}">${text}</a>` : text;
};

// 본문 이미지는 수집기가 저장한 /media/만 그린다. 외부 주소는 여는 순간 요청이 나가 열람 사실·URL 내용이 샌다
const image = md.renderer.rules.image;
md.renderer.rules.image = (tokens, idx, options, env, self) =>
  tokens[idx].attrGet("src").startsWith("/media/")
    ? image(tokens, idx, options, env, self)
    : escape(tokens[idx].content);

md.renderer.rules.wiki_cite = (tokens, idx) => {
  const { n } = tokens[idx].meta;
  return `<button type="button" class="cite" data-n="${n}" aria-label="출처 ${n}">[${n}]</button>`;
};

/** 문장·소제목의 `[[slug|제목]]`을 제목만 남긴 글로 바꾼다. */
export const plainText = (text) =>
  text.replace(WIKI_LINKS, (_, slug, label) => label || slug).trim();

/** 일반 Markdown 원문 초안을 안전하게(html: false) HTML로 바꾼다. */
export const renderMarkdown = (body) => md.render(body || "", { pages: {} });

/**
 * body_md를 HTML로 바꾸고 목차·연결 문서·출처 번호를 함께 돌려준다.
 * pages는 {slug: 문서}이며, 여기 있는 slug만 내부 링크가 된다.
 * headings[].raw는 search_rag가 section_title로 주는 소제목 원문이다.
 */
export function renderWiki(body, pages) {
  const env = { pages };
  const tokens = md.parse(escapeTableLinks(body || ""), env);
  const headings = [];
  const links = [];
  const cites = [];
  const sections = {};
  let section = "";
  tokens.forEach((token, i) => {
    if (token.type === "heading_open" && (token.tag === "h2" || token.tag === "h3")) {
      const id = `sec-${headings.length}`;
      token.attrSet("id", id);
      token.attrSet("tabindex", "-1");
      const raw = tokens[i + 1].content;
      section = plainText(raw);
      headings.push({ id, level: Number(token.tag[1]), text: section, raw });
    }
    for (const child of token.type === "inline" ? token.children : []) {
      const { slug, n } = child.meta || {};
      if (child.type === "wiki_link" && pages[slug] && !links.includes(slug)) links.push(slug);
      if (child.type === "wiki_cite" && !(n in sections)) {
        cites.push(n);
        sections[n] = section;
      }
    }
  });
  return { html: md.renderer.render(tokens, md.options, env), headings, links, cites, sections };
}
