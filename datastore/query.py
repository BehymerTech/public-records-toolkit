"""A small query language for entities, in the spirit of KQL. Standard library only.

    type:Person and tag:revoked                      field:value  (and / or / not, parentheses; terms side by side mean and)
    smith role:teacher                                a bare word matches a name, alias or state ID
    not tag:(legal or discipline)                     field:(a or b) is shorthand for field:a or field:b
    -tag:cleared                                      a leading minus means not
    name:"Jane Doe"                                   quotes match the whole value, ignoring case
    name:Doe* city:*ville                             * is a wildcard
    salary >= 50000   birth_year < 1980               comparisons (>, >=, <, <=) on a fact's value (numbers, or dates written 2024-01-01)
    has:photo   has:social   has:state_id             an entity has a photo, a social account, or any fact of that name

Fields: name, alias, type, tag, id, source (an evidence id cited), has, text (name, alias, state ID), or the name of any fact field (role, state_id, city...).
An unquoted value matches anywhere in the text; a quoted value must match all of it.
compile(text) returns (where_sql, args) for a query over `entities e`, or raises QueryError(message, position).
"""
import re

class QueryError(ValueError):
    def __init__(self, msg, pos=0):
        super().__init__(msg)
        self.msg, self.pos = msg, pos

TOKEN = re.compile(r'''\s*(?:(?P<lp>\()|(?P<rp>\))|(?P<op>>=|<=|>|<)|(?P<colon>:)|(?P<minus>-(?=[\w"(]))|(?P<q>"(?:[^"\\]|\\.)*")|(?P<w>[^\s():"<>]+))''')
RESERVED = {"name", "alias", "type", "tag", "id", "source", "has", "text"}
TYPES = {"person": "Person", "business": "Business", "address": "Address", "social": "Social"}

def tokenize(text):
    out, i = [], 0
    while i < len(text):
        m = TOKEN.match(text, i)
        if not m or m.end() == i:
            if text[i:].strip() == "":
                break
            raise QueryError(f"unexpected character {text[i:].strip()[:1]!r}", i)
        i = m.end()
        kind = m.lastgroup
        val = m.group(kind)
        if kind == "q":
            val = re.sub(r"\\(.)", r"\1", val[1:-1])
        out.append((kind, val, m.start(kind)))
    return out

def _like(v, exact, wild):
    v = v.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    if wild:
        v = v.replace("*", "%")
    return v if exact or wild else f"%{v}%"

class Parser:
    def __init__(self, text):
        self.t, self.i, self.args = tokenize(text), 0, []

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self):
        tok = self.peek(); self.i += 1; return tok

    def word(self, tok, kind="w"):
        return tok and tok[0] in ("w", "q") and tok[1]

    def parse(self):
        if not self.t:
            return "", []
        sql = self.expr()
        if self.peek():
            raise QueryError("unexpected " + repr(self.peek()[1]), self.peek()[2])
        return sql, self.args

    def is_kw(self, tok, kw):
        return tok and tok[0] == "w" and tok[1].lower() == kw

    def expr(self):                                  # or-level
        parts = [self.conj()]
        while self.is_kw(self.peek(), "or"):
            self.take(); parts.append(self.conj())
        return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"

    def conj(self):                                  # and-level, including implicit and
        parts = [self.unary()]
        while True:
            t = self.peek()
            if self.is_kw(t, "and"):
                self.take(); parts.append(self.unary())
            elif t and not (t[0] == "rp" or self.is_kw(t, "or")):
                parts.append(self.unary())
            else:
                break
        return parts[0] if len(parts) == 1 else "(" + " AND ".join(parts) + ")"

    def unary(self):
        t = self.peek()
        if t is None:
            raise QueryError("the query ends where a term was expected", len(self.t) and self.t[-1][2])
        if t[0] == "minus" or self.is_kw(t, "not"):
            self.take()
            return "NOT " + self.unary()
        if t[0] == "lp":
            self.take(); sql = self.expr()
            if not self.peek() or self.peek()[0] != "rp":
                raise QueryError("missing )", t[2])
            self.take(); return "(" + sql + ")"
        return self.term()

    def term(self):
        t = self.take()
        if t[0] not in ("w", "q"):
            raise QueryError(f"unexpected {t[1]!r}", t[2])
        nxt = self.peek()
        if t[0] == "w" and nxt and (nxt[0] in ("colon", "op")) and not self.is_kw(t, "and") and not self.is_kw(t, "or"):
            self.take()
            field = t[1].lower() if t[1].lower() in RESERVED else t[1]
            if nxt[0] == "colon":
                return self.field_value(field, t[2])
            v = self.take()
            if not v or v[0] not in ("w", "q"):
                raise QueryError(f"{field} {nxt[1]} needs a value", nxt[2])
            return self.compare(field, nxt[1], v[1])
        return self.free(t[1], t[0] == "q", t[2])

    # ---- term builders ----
    def free(self, v, exact, pos):
        like = _like(v, exact, "*" in v and not exact)
        self.args += [like, like, like]
        return ("(e.name LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM entity_aliases a WHERE a.entity_id=e.id AND a.alias LIKE ? ESCAPE '\\') "
                "OR EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field IN ('alias','state_id') AND f.value LIKE ? ESCAPE '\\'))")

    def values(self, pos):
        """After field: a value or (a or b ...). Returns [(value, quoted)], with 'or' lists allowed in parentheses."""
        t = self.take()
        if t is None:
            raise QueryError("a value is needed after the colon", pos)
        if t[0] == "lp":
            vals = []
            while True:
                v = self.take()
                if v is None:
                    raise QueryError("missing )", t[2])
                if v[0] == "rp":
                    break
                if self.is_kw(v, "or") or self.is_kw(v, "and"):
                    continue
                if v[0] not in ("w", "q"):
                    raise QueryError(f"unexpected {v[1]!r}", v[2])
                vals.append((v[1], v[0] == "q"))
            if not vals:
                raise QueryError("empty ( )", t[2])
            return vals
        if t[0] not in ("w", "q"):
            raise QueryError("a value is needed after the colon", t[2])
        return [(t[1], t[0] == "q")]

    def field_value(self, field, pos):
        vals = self.values(pos)
        parts = [self.one(field, v, q, pos) for v, q in vals]
        return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"

    def one(self, field, v, quoted, pos):
        wild = "*" in v and not quoted
        like = _like(v, quoted, wild)
        if field == "type":
            key = TYPES.get(v.lower())
            if not key:
                raise QueryError("type is one of Person, Business, Address, Social", pos)
            self.args.append(key); return "e.type=?"
        if field == "id":
            self.args.append(v); return "e.id=?"
        if field == "name":
            self.args.append(like); return "e.name LIKE ? ESCAPE '\\'"
        if field == "alias":
            self.args.append(like); return "EXISTS (SELECT 1 FROM entity_aliases a WHERE a.entity_id=e.id AND a.alias LIKE ? ESCAPE '\\')"
        if field == "text":
            return self.free(v, quoted, pos)
        if field == "tag":
            self.args.append(v.lower()); return "EXISTS (SELECT 1 FROM entity_tags t WHERE t.entity_id=e.id AND t.tag_id=? AND t.source!='suppressed')"
        if field == "source":
            self.args += [f"%{v}%", f"%{v}%"]
            return "(e.source_evidence LIKE ? OR EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.source_evidence LIKE ?))"
        if field == "has":
            k = v.lower()
            if k == "photo":
                return "EXISTS (SELECT 1 FROM entity_photos p WHERE p.entity_id=e.id)"
            if k == "social":
                return "EXISTS (SELECT 1 FROM links l WHERE l.b_entity_id=e.id AND l.kind='account of')"
            if k == "alias":
                return "EXISTS (SELECT 1 FROM entity_aliases a WHERE a.entity_id=e.id)"
            if k == "tag":
                return "EXISTS (SELECT 1 FROM entity_tags t WHERE t.entity_id=e.id AND t.source!='suppressed')"
            self.args.append(v); return "EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field=?)"
        # any other word is a fact field
        self.args += [field, like]
        return "EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field=? AND f.value LIKE ? ESCAPE '\\')"

    def compare(self, field, op, v):
        if field in RESERVED:
            raise QueryError(f"{field} cannot be compared with {op}", 0)
        num = re.fullmatch(r"-?\d+(\.\d+)?", v) is not None
        self.args += [field, v]
        col = "CAST(f.value AS REAL)" if num else "f.value"
        extra = " AND f.value GLOB '[0-9.-]*'" if num else ""
        if num:
            self.args[-1] = float(v)
        return f"EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field=?{extra} AND {col} {op} ?)"

def compile(text):
    sql, args = Parser(text or "").parse()
    return sql, args
