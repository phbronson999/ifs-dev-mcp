"""Search and read the documentation vault and its agent skills."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import preferences
from .config import Settings

WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")
FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.S)


@dataclass
class Note:
    path: Path
    rel: str
    title: str
    aliases: list[str]
    tags: list[str]
    body: str
    tf: dict[str, int] = field(default_factory=dict)
    head_words: set[str] = field(default_factory=set)


def _words(text: str) -> list[str]:
    out = []
    for w in WORD.findall(text):
        lw = w.lower()
        out.append(lw)
        # Split CamelCase and snake_case so `CustomerOrder` also matches `customer order`.
        parts = [p.lower() for p in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", w.replace("_", " "))]
        if len(parts) > 1:
            out += parts
    return out


def _yaml_list(fm: str, key: str) -> list[str]:
    m = re.search(rf"^{key}:[ \t]*(.*)$", fm, re.M)
    if not m:
        return []
    inline = m.group(1).strip()
    if inline.startswith("["):
        return [x.strip().strip("'\"") for x in inline.strip("[]").split(",") if x.strip()]
    if inline:
        return [inline.strip("'\"")]
    items = []
    for line in fm[m.end():].lstrip("\r\n").splitlines():
        s = line.strip()
        if s.startswith("- "):
            items.append(s[2:].strip().strip("'\""))
        elif s:
            break
    return items


class Docs:
    def __init__(self, settings: Settings):
        self.s = settings
        self.root = Path(settings.docs) if settings.docs else None
        self.notes: list[Note] = []
        self.df: dict[str, int] = {}
        self._loaded_sig: tuple | None = None

    # -- loading --

    def _md_files(self) -> list[Path]:
        if not self.root or not self.root.is_dir():
            return []
        excl = set(self.s.docs_exclude)
        out = []
        for p in self.root.rglob("*.md"):
            rel_parts = p.relative_to(self.root).parts
            if any(part in excl for part in rel_parts[:-1]):
                continue
            out.append(p)
        return out

    def load(self) -> None:
        files = self._md_files()
        sig = (len(files), max((f.stat().st_mtime_ns for f in files), default=0))
        if sig == self._loaded_sig:
            return
        notes, df = [], {}
        for f in files:
            text = f.read_text(encoding="utf-8", errors="replace")
            fm_m = FRONTMATTER.match(text)
            fm = fm_m.group(1) if fm_m else ""
            body = text[fm_m.end():] if fm_m else text
            n = Note(
                path=f,
                rel=str(f.relative_to(self.root)).replace("\\", "/"),
                title=f.stem if f.stem != "README" else f.parent.name,
                aliases=_yaml_list(fm, "aliases"),
                tags=_yaml_list(fm, "tags"),
                body=body,
            )
            for w in _words(body):
                n.tf[w] = n.tf.get(w, 0) + 1
            heads = " ".join(re.findall(r"^#+\s+(.*)$", body, re.M))
            n.head_words = set(_words(" ".join([n.title, *n.aliases, *n.tags, heads])))
            for w in set(n.tf) | n.head_words:
                df[w] = df.get(w, 0) + 1
            notes.append(n)
        self.notes, self.df, self._loaded_sig = notes, df, sig

    # -- search / read --

    def search(self, query: str, limit: int = 10) -> str:
        self.load()
        if not self.notes:
            return f"No notes found in the docs folder {self.root}."
        terms = list(dict.fromkeys(w.lower() for w in WORD.findall(query)))
        if not terms:
            return "Empty query."
        n_docs = len(self.notes)
        scored = []
        phrase = query.strip().lower()
        for n in self.notes:
            score = 0.0
            for t in terms:
                idf = math.log(1 + n_docs / (1 + self.df.get(t, 0)))
                tf = n.tf.get(t, 0)
                if tf:
                    score += idf * (1 + math.log(tf))
                if t in n.head_words:
                    score += 3 * idf
            if len(terms) > 1 and phrase in n.body.lower():
                score *= 1.5
            if phrase == n.title.lower() or phrase in (a.lower() for a in n.aliases):
                score += 20
            if score:
                scored.append((score, n))
        scored.sort(key=lambda x: -x[0])
        if not scored:
            return f"No notes match {query!r}."
        out = []
        for score, n in scored[:limit]:
            out.append(f"## {n.title}  ({n.rel})")
            if n.tags:
                out.append(f"tags: {', '.join(n.tags)}")
            out.append(self._snippet(n, terms))
            out.append("")
        return "\n".join(out).rstrip()

    @staticmethod
    def _snippet(n: Note, terms: list[str], width: int = 300) -> str:
        low = n.body.lower()
        best = min((i for t in terms if (i := low.find(t)) >= 0), default=0)
        start = max(0, best - width // 3)
        s = n.body[start:start + width].replace("\n", " ")
        return ("…" if start else "") + re.sub(r"\s+", " ", s).strip() + "…"

    def _resolve(self, note: str) -> Note | None:
        self.load()
        key = note.strip().removeprefix("[[").removesuffix("]]").split("|")[0].split("#")[0].strip()
        key_l = key.lower().removesuffix(".md")
        for n in self.notes:
            if n.rel.lower().removesuffix(".md") == key_l.replace("\\", "/"):
                return n
        for n in self.notes:
            if n.path.stem.lower() == key_l or n.title.lower() == key_l:
                return n
        for n in self.notes:
            if key_l in (a.lower() for a in n.aliases):
                return n
        return None

    def read(self, note: str, heading: str | None = None) -> str:
        n = self._resolve(note)
        if n is None:
            return f"No note named {note!r}. Use search_docs to find one."
        text = n.path.read_text(encoding="utf-8", errors="replace")
        if heading:
            sec = _section(text, heading)
            if sec is None:
                heads = re.findall(r"^#+\s+(.*)$", text, re.M)
                return f"No heading {heading!r} in {n.rel}. Headings: " + "; ".join(heads)
            text = sec
        return f"<!-- {n.rel} -->\n{text}"

    # -- skills --

    def skill_dirs(self) -> dict[str, Path]:
        """Vault skills, plus the ifs-codebase skill ifsdep-ai writes next to its index."""
        out: dict[str, Path] = {}
        roots = []
        if self.root:
            roots.append(self.root / ".claude" / "skills")
        if self.s.ifsdep_index:
            roots.append(Path(self.s.ifsdep_index).parent / ".claude" / "skills")
        for r in roots:
            if r.is_dir():
                for d in sorted(r.iterdir()):
                    if (d / "SKILL.md").is_file():
                        out.setdefault(d.name, d)
        return out

    def skills_summary(self) -> str:
        lines = []
        for name, d in self.skill_dirs().items():
            fm = FRONTMATTER.match((d / "SKILL.md").read_text("utf-8", errors="replace"))
            desc = ""
            if fm:
                m = re.search(r"^description:\s*(.*)$", fm.group(1), re.M)
                desc = m.group(1).strip().strip("'\"") if m else ""
            extra = [str(p.relative_to(d)).replace("\\", "/") for p in d.rglob("*") if p.is_file() and p.name != "SKILL.md"]
            lines.append(f"- {name}: {desc}" + (f"\n  files: {', '.join(extra)}" if extra else ""))
        return "\n".join(lines) or "No skills found."

    def read_skill(self, name: str, file: str | None = None) -> str:
        d = self.skill_dirs().get(name)
        if d is None:
            return f"No skill {name!r}. Skills: {', '.join(self.skill_dirs())}"
        target = (d / (file or "SKILL.md")).resolve()
        if not target.is_relative_to(d.resolve()) or not target.is_file():
            return f"No file {file!r} in skill {name}."
        text = target.read_text(encoding="utf-8", errors="replace")
        if target.name == "SKILL.md" and target.parent == d.resolve():
            prefs, _ = preferences.parse(self.s.preferences)
            extra = preferences.skill_section(preferences.for_skill(prefs, name))
            if extra:
                text = text.rstrip("\n") + "\n" + extra
        return text


def _section(text: str, heading: str) -> str | None:
    lines = text.splitlines()
    want = heading.strip().lstrip("#").strip().lower()
    for i, line in enumerate(lines):
        m = re.match(r"^(#+)\s+(.*)$", line)
        if m and m.group(2).strip().lower() == want:
            level = len(m.group(1))
            end = len(lines)
            for j in range(i + 1, len(lines)):
                m2 = re.match(r"^(#+)\s", lines[j])
                if m2 and len(m2.group(1)) <= level:
                    end = j
                    break
            return "\n".join(lines[i:end])
    return None
