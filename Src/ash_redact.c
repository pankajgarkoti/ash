/* ash_redact.c - port of src/redact.py, conservative secret redaction.
 *
 * Everything that reaches stdout, a transcript, or a provider prompt passes
 * through ash_clean_and_redact(). The port is deliberately over-redacting:
 * leaking a secret is worse than mangling a benign long token. Patterns are
 * applied in the same order as the Python source of truth.
 */
#include "ash_port.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

static int
is_word(unsigned char c)
{
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
	   (c >= '0' && c <= '9') || c == '_';
}

static int
is_tok(unsigned char c)
{
    return is_word(c) || c == '-' || c == '+' || c == '/' || c == '=';
}

static int
is_space(unsigned char c)
{
    return c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '\v' ||
	   c == '\f';
}

/* Strip bracketed-paste markers and ANSI/CSI escapes, then trim. */
static char *
clean_line(const char *s)
{
    char *out = (char *) malloc(strlen(s ? s : "") + 1);
    size_t k = 0, start, end;
    const unsigned char *p = (const unsigned char *) (s ? s : "");

    if (!out)
	return NULL;
    while (*p) {
	if (*p == 0x1b && (p[1] == '[' || p[1] == 0x9b)) {
	    const unsigned char *q = p + 2;
	    if (*q == 0x9b)
		q = p + 1;
	    while (*q && !(*q >= '@' && *q <= '~'))
		q++;
	    if (*q)
		q++;
	    p = q;
	    continue;
	}
	if (*p == 0x1b && (p[1] == '(' || p[1] == ')')) {
	    p += 3;
	    continue;
	}
	out[k++] = (char) *p++;
    }
    out[k] = '\0';
    start = 0;
    while (out[start] && is_space((unsigned char) out[start]))
	start++;
    end = strlen(out);
    while (end > start && is_space((unsigned char) out[end - 1]))
	end--;
    memmove(out, out + start, end - start);
    out[end - start] = '\0';
    return out;
}

/* matcher(base, p, &repl): return the byte length of a match starting at p,
 * or 0. base is the start of the string, so p[-1] gives the previous byte
 * for \b word-boundary checks. repl points to static/held storage. */
typedef size_t (*match_fn)(const char *base, const char *p, const char **repl);

static char *
redact_pass(const char *s, match_fn matcher)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    const char *p = s;

    while (*p) {
	const char *repl = NULL;
	size_t n = matcher(s, p, &repl);
	if (n > 0 && repl) {
	    ash_buf_add(&buf, &len, &cap, "%s", repl);
	    p += n;
	} else {
	    ash_buf_add(&buf, &len, &cap, "%c", *p);
	    p++;
	}
    }
    if (!buf) {
	buf = (char *) malloc(1);
	if (buf)
	    buf[0] = '\0';
    }
    return buf;
}

static int
boundary_before(const char *base, const char *p)
{
    return (p == base) || !is_word((unsigned char) p[-1]);
}

/* P1: AKIA[0-9A-Z]{16} */
static size_t
m_aws(const char *base, const char *p, const char **repl)
{
    int i;
    (void) base;
    if (strncmp(p, "AKIA", 4) != 0)
	return 0;
    for (i = 0; i < 16; i++) {
	unsigned char c = (unsigned char) p[4 + i];
	if (!((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')))
	    return 0;
    }
    *repl = "[REDACTED_AWS_KEY]";
    return 20;
}

/* P2: (?i)\b(ghp|gho|github_pat)_[A-Za-z0-9_]+ */
static size_t
m_gh(const char *base, const char *p, const char **repl)
{
    static const char *pfx[] = { "github_pat_", "ghp_", "gho_", NULL };
    int i;
    if (!boundary_before(base, p))
	return 0;
    for (i = 0; pfx[i]; i++) {
	size_t pl = strlen(pfx[i]);
	if (strncasecmp(p, pfx[i], pl) == 0) {
	    size_t j = pl;
	    while (p[j] && (isalnum((unsigned char) p[j]) || p[j] == '_'))
		j++;
	    if (j > pl) {
		*repl = "[REDACTED_GH_TOKEN]";
		return j;
	    }
	}
    }
    return 0;
}

/* P3: (?i)\b(xox[baprs]-[A-Za-z0-9-]+) */
static size_t
m_slack(const char *base, const char *p, const char **repl)
{
    if (!boundary_before(base, p))
	return 0;
    if (strncasecmp(p, "xox", 3) == 0 && strchr("baprsBAPRS", p[3]) &&
	p[4] == '-') {
	size_t j = 5;
	while (p[j] && (isalnum((unsigned char) p[j]) || p[j] == '-'))
	    j++;
	if (j > 5) {
	    *repl = "[REDACTED_SLACK_TOKEN]";
	    return j;
	}
    }
    return 0;
}

/* P4: (?i)\bbearer\s+[A-Za-z0-9\-._~+/=]{8,} */
static size_t
m_bearer(const char *base, const char *p, const char **repl)
{
    size_t j, k;
    if (!boundary_before(base, p))
	return 0;
    if (strncasecmp(p, "bearer", 6) != 0 || !is_space((unsigned char) p[6]))
	return 0;
    j = 6;
    while (p[j] && is_space((unsigned char) p[j]))
	j++;
    k = j;
    while (p[k] && (isalnum((unsigned char) p[k]) ||
		    strchr("-._~+/=", p[k]) != NULL))
	k++;
    if (k - j >= 8) {
	*repl = "Bearer [REDACTED]";
	return k;
    }
    return 0;
}

/* P5: (?i)\b(api[_-]?key|apikey|secret|passwd|password|token)\b
 *     [ \t]*[:=]?[ \t]*['\"]?\S+   ->  group1 + "=[REDACTED]"          */
static size_t
m_secret(const char *base, const char *p, const char **repl)
{
    static const char *kws[] = { "api_key", "api-key", "apikey",
				 "secret", "passwd", "password", "token", NULL };
    int i;
    static char held[128];

    if (!boundary_before(base, p))
	return 0;
    for (i = 0; kws[i]; i++) {
	size_t kl = strlen(kws[i]);
	if (strncasecmp(p, kws[i], kl) == 0 &&
	    !is_word((unsigned char) p[kl])) {
	    size_t j = kl, k;
	    while (p[j] == ' ' || p[j] == '\t')
		j++;
	    if (p[j] == ':' || p[j] == '=')
		j++;
	    while (p[j] == ' ' || p[j] == '\t')
		j++;
	    if (p[j] == '\'' || p[j] == '"')
		j++;
	    k = j;
	    while (p[k] && !is_space((unsigned char) p[k]))
		k++;
	    if (k > j) {
		snprintf(held, sizeof(held), "%.*s=[REDACTED]",
			 (int) kl, p);
		*repl = held;
		return k;
	    }
	    return 0;
	}
    }
    return 0;
}

/* P6: PEM private key blocks (non-greedy). */
static size_t
m_pem(const char *base, const char *p, const char **repl)
{
    const char *begin = "-----BEGIN ";
    const char *end = "-----END ";
    const char *tail = "PRIVATE KEY-----";
    const char *q, *r;
    (void) base;
    if (strncmp(p, begin, 11) != 0)
	return 0;
    q = strstr(p, tail);
    if (!q)
	return 0;
    q += 16;
    r = strstr(q, end);
    if (!r)
	return 0;
    r = strstr(r, tail);
    if (!r)
	return 0;
    r += 16;
    *repl = "[REDACTED_PRIVATE_KEY]";
    return (size_t) (r - p);
}

/* P7: \b[A-Za-z0-9_\-+/=]{24,}\b  (conservative: any 24+ token run).
 *
 * Path-aware (3 Dec): an ordinary absolute or relative file path is not a
 * secret. A run of path characters that contains at least one '/' is emitted
 * verbatim segment by segment, and only a 24+ word-bounded run inside a
 * segment is replaced. This keeps long real paths in tool output while the
 * credential-shaped passes above (P1-P6) still redact tokens and secrets.
 */
static int
is_path_char(unsigned char c)
{
    return is_word(c) || c == '/' || c == '.' || c == '-' || c == '+' ||
	   c == '~';
}

static size_t
m_blob(const char *base, const char *p, const char **repl)
{
    size_t j = 0;
    (void) base;
    if (!is_word((unsigned char) p[0]))
	return 0;
    while (p[j] && is_tok((unsigned char) p[j]))
	j++;
    if (j >= 24 && is_word((unsigned char) p[j - 1])) {
	*repl = "[REDACTED]";
	return j;
    }
    return 0;
}

/* Emit one is_tok run the way P7 always did: leading/trailing non-word token
 * characters stay, a 24+ word-bounded core becomes [REDACTED]. */
static void
add_blob_run(char **buf, size_t *len, size_t *cap, const char *t,
	     const char *u)
{
    const char *fw = t, *lw = u;
    while (fw < u && !is_word((unsigned char) *fw))
	fw++;
    while (lw > fw && !is_word((unsigned char) lw[-1]))
	lw--;
    if (lw - fw >= 24) {
	ash_buf_add(buf, len, cap, "%.*s", (int) (fw - t), t);
	ash_buf_add(buf, len, cap, "[REDACTED]");
	ash_buf_add(buf, len, cap, "%.*s", (int) (u - lw), lw);
    } else {
	ash_buf_add(buf, len, cap, "%.*s", (int) (u - t), t);
    }
}

/* Like redact_pass(m_blob), but a path-shaped run is exempt as a whole. */
static char *
redact_blobs(const char *s)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    const char *p = s;

    while (*p) {
	if (is_path_char((unsigned char) *p) &&
	    (p == s || !is_path_char((unsigned char) p[-1]))) {
	    const char *q = p;
	    int has_slash = 0;
	    while (*q && is_path_char((unsigned char) *q)) {
		if (*q == '/')
		    has_slash = 1;
		q++;
	    }
	    if (has_slash) {
		const char *r = p;
		while (r < q) {
		    if (*r == '/') {
			ash_buf_add(&buf, &len, &cap, "/");
			r++;
			continue;
		    }
		    const char *seg = r;
		    while (r < q && *r != '/')
			r++;
		    const char *t = seg;
		    while (t < r) {
			if (!is_tok((unsigned char) *t)) {
			    ash_buf_add(&buf, &len, &cap, "%c", *t);
			    t++;
			    continue;
			}
			const char *u = t;
			while (u < r && is_tok((unsigned char) *u))
			    u++;
			add_blob_run(&buf, &len, &cap, t, u);
			t = u;
		    }
		}
		p = q;
		continue;
	    }
	}
	const char *repl = NULL;
	size_t n = m_blob(s, p, &repl);
	if (n > 0 && repl) {
	    ash_buf_add(&buf, &len, &cap, "%s", repl);
	    p += n;
	} else {
	    ash_buf_add(&buf, &len, &cap, "%c", *p);
	    p++;
	}
    }
    if (!buf) {
	buf = (char *) malloc(1);
	if (buf)
	    buf[0] = '\0';
    }
    return buf;
}

char *
ash_clean_and_redact(const char *text)
{
    char *clean = clean_line(text ? text : "");
    char *a, *b, *c, *d, *e, *f, *g;
    if (!clean)
	return NULL;
    a = redact_pass(clean, m_aws);
    b = redact_pass(a, m_gh);
    c = redact_pass(b, m_slack);
    d = redact_pass(c, m_bearer);
    e = redact_pass(d, m_secret);
    f = redact_pass(e, m_pem);
    g = redact_blobs(f);
    free(clean); free(a); free(b); free(c); free(d); free(e); free(f);
    return g;
}
