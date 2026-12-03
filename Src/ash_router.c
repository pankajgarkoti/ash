/* ash_router.c - local query/command routing, all weights compiled in.
 *
 * A faithful pure-C port of src/ash_router.py (RouterState.route):
 *   classical.route  = shell-shape rules + multinomial Naive Bayes
 *   hybrid_route     = classical, overridden by a hashing logistic
 *                      regression only on the uncertain slice
 *   cnn              = small char CNN (embedding -> relu -> conv1d ->
 *                      relu -> max-over-time -> linear); c2 is dead in the
 *                      Python forward and is intentionally not shipped.
 * The final label upgrades command->query when the CNN says query, exactly
 * like the Python hybrid+cnn combiner.
 *
 * No runtime file reads: every weight comes from ash_router_model.h, which
 * tools/export_router.py generates and the build compiles into Src/zsh.
 * MD5 (public-domain RFC 1321) reproduces hashlib.md5 for the feature hash.
 */
#include "ash_port.h"
#include "ash_router_model.h"
#include "oc_honest_router_model.h"

#include <ctype.h>
#include <math.h>
#include <regex.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#define LOW_THRESH  0.95
#define TINY_THRESH 0.7

/* ---------------------------- MD5 (RFC 1321) ---------------------------- */
static const uint32_t MD5_K[64] = {
    0xd76aa478,0xe8c7b756,0x242070db,0xc1bdceee,0xf57c0faf,0x4787c62a,
    0xa8304613,0xfd469501,0x698098d8,0x8b44f7af,0xffff5bb1,0x895cd7be,
    0x6b901122,0xfd987193,0xa679438e,0x49b40821,0xf61e2562,0xc040b340,
    0x265e5a51,0xe9b6c7aa,0xd62f105d,0x02441453,0xd8a1e681,0xe7d3fbc8,
    0x21e1cde6,0xc33707d6,0xf4d50d87,0x455a14ed,0xa9e3e905,0xfcefa3f8,
    0x676f02d9,0x8d2a4c8a,0xfffa3942,0x8771f681,0x6d9d6122,0xfde5380c,
    0xa4beea44,0x4bdecfa9,0xf6bb4b60,0xbebfbc70,0x289b7ec6,0xeaa127fa,
    0xd4ef3085,0x04881d05,0xd9d4d039,0xe6db99e5,0x1fa27cf8,0xc4ac5665,
    0xf4292244,0x432aff97,0xab9423a7,0xfc93a039,0x655b59c3,0x8f0ccc92,
    0xffeff47d,0x85845dd1,0x6fa87e4f,0xfe2ce6e0,0xa3014314,0x4e0811a1,
    0xf7537e82,0xbd3af235,0x2ad7d2bb,0xeb86d391
};
static const uint32_t MD5_S[64] = {
    7,12,17,22,7,12,17,22,7,12,17,22,7,12,17,22,
    5,9,14,20,5,9,14,20,5,9,14,20,5,9,14,20,
    4,11,16,23,4,11,16,23,4,11,16,23,4,11,16,23,
    6,10,15,21,6,10,15,21,6,10,15,21,6,10,15,21
};

static uint32_t
rotl(uint32_t x, uint32_t c)
{
    return (x << c) | (x >> (32 - c));
}

static void
md5(const unsigned char *msg, size_t len, unsigned char out[16])
{
    uint32_t h[4] = { 0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476 };
    size_t total = ((len + 8) / 64 + 1) * 64;
    unsigned char *buf = (unsigned char *) calloc(total, 1);
    uint64_t bits = (uint64_t) len * 8;
    size_t i, off;
    if (!buf)
	return;
    memcpy(buf, msg, len);
    buf[len] = 0x80;
    for (i = 0; i < 8; i++)
	buf[total - 8 + i] = (unsigned char) (bits >> (8 * i));
    for (off = 0; off < total; off += 64) {
	uint32_t w[16], a, b, c, d, f, g, tmp;
	int j;
	for (j = 0; j < 16; j++)
	    w[j] = (uint32_t) buf[off + j * 4] |
		   ((uint32_t) buf[off + j * 4 + 1] << 8) |
		   ((uint32_t) buf[off + j * 4 + 2] << 16) |
		   ((uint32_t) buf[off + j * 4 + 3] << 24);
	a = h[0]; b = h[1]; c = h[2]; d = h[3];
	for (j = 0; j < 64; j++) {
	    if (j < 16)      { f = (b & c) | (~b & d); g = (uint32_t) j; }
	    else if (j < 32) { f = (d & b) | (~d & c); g = (5 * j + 1) % 16; }
	    else if (j < 48) { f = b ^ c ^ d;           g = (3 * j + 5) % 16; }
	    else             { f = c ^ (b | ~d);        g = (7 * j) % 16; }
	    tmp = d;
	    d = c;
	    c = b;
	    b = b + rotl(a + f + MD5_K[j] + w[g], MD5_S[j]);
	    a = tmp;
	}
	h[0] += a; h[1] += b; h[2] += c; h[3] += d;
    }
    for (i = 0; i < 4; i++) {
	out[i * 4]     = (unsigned char) (h[i] & 0xff);
	out[i * 4 + 1] = (unsigned char) ((h[i] >> 8) & 0xff);
	out[i * 4 + 2] = (unsigned char) ((h[i] >> 16) & 0xff);
	out[i * 4 + 3] = (unsigned char) ((h[i] >> 24) & 0xff);
    }
    free(buf);
}

/* N = int(md5hex,16); N % hsize == low 13 bits == (d14<<8|d15)%hsize. */
static int
hash_index(const char *feat)
{
    unsigned char d[16];
    md5((const unsigned char *) feat, strlen(feat), d);
    return (int) ((((uint32_t) d[14] << 8) | d[15]) % ASH_TINY_HSIZE);
}

/* ---------------------------- tiny helpers ---------------------------- */
static char *
lower_dup(const char *s)
{
    char *o = ash_strdup(s ? s : "");
    size_t i;
    if (!o)
	return NULL;
    for (i = 0; o[i]; i++)
	if (o[i] >= 'A' && o[i] <= 'Z')
	    o[i] = (char) (o[i] - 'A' + 'a');
    return o;
}

/* words = re.findall(r"[a-z']+", text.lower()) */
static int
extract_words(const char *lower, char ***out)
{
    char **arr = NULL;
    int n = 0, cap = 0;
    const char *p = lower;
    while (*p) {
	const char *s;
	size_t l;
	while (*p && !(((*p >= 'a' && *p <= 'z') || *p == '\'')))
	    p++;
	if (!*p)
	    break;
	s = p;
	while (*p && ((*p >= 'a' && *p <= 'z') || *p == '\''))
	    p++;
	l = (size_t) (p - s);
	if (n == cap) {
	    cap = cap ? cap * 2 : 16;
	    arr = (char **) realloc(arr, (size_t) cap * sizeof(char *));
	}
	arr[n++] = ash_strndup(s, l);
    }
    *out = arr;
    return n;
}

static void
free_words(char **w, int n)
{
    int i;
    for (i = 0; i < n; i++)
	free(w[i]);
    free(w);
}

typedef struct {
    char **items;
    int n, cap;
} strset;

static void
set_add(strset *s, char *owned)
{
    int i;
    for (i = 0; i < s->n; i++)
	if (!strcmp(s->items[i], owned)) {
	    free(owned);
	    return;
	}
    if (s->n == s->cap) {
	s->cap = s->cap ? s->cap * 2 : 32;
	s->items = (char **) realloc(s->items, (size_t) s->cap * sizeof(char *));
    }
    s->items[s->n++] = owned;
}

static void
set_addf(strset *s, const char *fmt, ...)
{
    va_list ap;
    char *buf = (char *) malloc(512);
    if (!buf)
	return;
    va_start(ap, fmt);
    vsnprintf(buf, 512, fmt, ap);
    va_end(ap);
    set_add(s, buf);
}

static void
set_free(strset *s)
{
    int i;
    for (i = 0; i < s->n; i++)
	free(s->items[i]);
    free(s->items);
    memset(s, 0, sizeof(*s));
}

/* ---------------------------- classical ------------------------------ */
static const char *const KNOWN_CMDS[] = {
    "git","docker","kubectl","sudo","apt","dnf","yum","brew","npm","node",
    "python3","python","pip","pipx","cargo","go","rustc","gcc","make","cmake",
    "ls","cd","cp","mv","rm","mkdir","rmdir","touch","cat","head","tail",
    "less","more","grep","rg","fd","find","awk","sed","jq","yq","curl","wget",
    "ssh","scp","rsync","tmux","vim","nvim","nano","code","claude","gh",
    "glab","stow","systemctl","journalctl","dmesg","ps","kill","top","htop",
    "df","du","mount","tar","zip","unzip","chmod","chown","export","alias",
    "unalias","source","echo","printf","test","true","false","pwd","whoami",
    "hostname","env","history","fc","jobs","bg","fg","trap","terraform",
    "ansible","ffmpeg","convert","podman","just","task","make","conda",
    "mamba","sqlite3","psql","mysql","redis-cli","ffmpeg","ffprobe",NULL
};

static int
rx_match(const char *pat, const char *text)
{
    regex_t re;
    int r;
    if (regcomp(&re, pat, REG_EXTENDED | REG_ICASE) != 0)
	return 0;
    r = regexec(&re, text, 0, NULL, 0) == 0;
    regfree(&re);
    return r;
}

typedef struct {
    int    matched;
    char   label[16];
    double conf;
    char   via[32];
} route_t;

static route_t
rule_label(const char *text)
{
    route_t r;
    char *s;
    char *word;
    size_t k;
    static const char *const shapes[] = {
	"[|<>]",
	"(&&|[|][|]|;)[[:space:]]*[^[:space:]]",
	"[][*?{}~]",
	"^[[:space:]]*[A-Za-z_][A-Za-z0-9_]*=",
	"(^|[[:space:]])(sudo|env|nohup|time|watch|xargs)[[:space:]]",
	"(^|[[:space:]])-[A-Za-z]{1,3}([^[:alnum:]_]|$)",
	"(^|[[:space:]])--[a-z][a-z-]*([^[:alnum:]_]|$)",
	"(^|[[:space:]])(~/|/|\\./|\\.\\./)",
	"\\\\$",
	"\\$\\(|\\$\\{|`",
	NULL
    };
    int i;

    memset(&r, 0, sizeof(r));
    s = ash_strdup(text ? text : "");
    /* strip */
    {
	char *p = s;
	while (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r')
	    p++;
	memmove(s, p, strlen(p) + 1);
	k = strlen(s);
	while (k && (s[k - 1] == ' ' || s[k - 1] == '\t' ||
		     s[k - 1] == '\n' || s[k - 1] == '\r'))
	    s[--k] = '\0';
    }
    if (s[0] == '?') {
	r.matched = 1; snprintf(r.label, sizeof(r.label), "query");
	r.conf = 1.0; snprintf(r.via, sizeof(r.via), "sigil-?");
	free(s); return r;
    }
    if (s[0] == '!') {
	r.matched = 1; snprintf(r.label, sizeof(r.label), "command");
	r.conf = 1.0; snprintf(r.via, sizeof(r.via), "sigil-!");
	free(s); return r;
    }
    /* first_raw = exact-case first word */
    word = ash_strdup(s);
    {
	char *p = strpbrk(word, " \t\n\r");
	if (p)
	    *p = '\0';
    }
    for (i = 0; KNOWN_CMDS[i]; i++) {
	if (!strcmp(word, KNOWN_CMDS[i])) {
	    r.matched = 1; snprintf(r.label, sizeof(r.label), "command");
	    r.conf = 0.99;
	    snprintf(r.via, sizeof(r.via), "known-cmd:%s", word);
	    free(word); free(s); return r;
	}
    }
    free(word);
    for (i = 0; shapes[i]; i++) {
	if (rx_match(shapes[i], s)) {
	    r.matched = 1; snprintf(r.label, sizeof(r.label), "command");
	    r.conf = 0.95; snprintf(r.via, sizeof(r.via), "shell-shape");
	    free(s); return r;
	}
    }
    /* nl-hint: >=4 words, question hint, no | < > $ ` */
    {
	int words = 0;
	const char *p = s;
	while (*p) {
	    while (*p == ' ' || *p == '\t')
		p++;
	    if (*p)
		words++;
	    while (*p && *p != ' ' && *p != '\t')
		p++;
	}
	if (words >= 4 &&
	    rx_match("^(how|what|why|where|when|which|who|can you|could you|"
		     "please|explain|show me|help)([^[:alnum:]_]|$)", s) &&
	    !strpbrk(s, "|<>$`")) {
	    r.matched = 1; snprintf(r.label, sizeof(r.label), "query");
	    r.conf = 0.85; snprintf(r.via, sizeof(r.via), "nl-hint");
	    free(s); return r;
	}
    }
    free(s);
    return r;
}

static int
vocab_lookup(const char *token)
{
    int lo = 0, hi = ASH_NB_VOCAB - 1;
    while (lo <= hi) {
	int mid = (lo + hi) / 2;
	int c = strcmp(token, ash_nb_vocab[mid]);
	if (c == 0)
	    return mid;
	if (c < 0)
	    hi = mid - 1;
	else
	    lo = mid + 1;
    }
    return -1;
}

static route_t
nb_predict(const char *text)
{
    route_t r;
    char *lower = lower_dup(text ? text : "");
    char **words = NULL;
    int nw = extract_words(lower, &words);
    double score[2] = { ash_nb_logprior[0], ash_nb_logprior[1] };
    double m, e0, e1, z, conf;
    int i, j, idx;
    char tok[128];

    memset(&r, 0, sizeof(r));
    snprintf(r.via, sizeof(r.via), "nb");
    for (i = 0; i < nw; i++) {
	snprintf(tok, sizeof(tok), "w:%s", words[i]);
	idx = vocab_lookup(tok);
	score[0] += idx >= 0 ? ash_nb_loglik_0[idx] : ash_nb_unk[0];
	score[1] += idx >= 0 ? ash_nb_loglik_1[idx] : ash_nb_unk[1];
	if (strlen(words[i]) >= 5) {
	    size_t wl = strlen(words[i]);
	    for (j = 0; (size_t) j + 3 <= wl; j++) {
		snprintf(tok, sizeof(tok), "g:%.3s", words[i] + j);
		idx = vocab_lookup(tok);
		score[0] += idx >= 0 ? ash_nb_loglik_0[idx] : ash_nb_unk[0];
		score[1] += idx >= 0 ? ash_nb_loglik_1[idx] : ash_nb_unk[1];
	    }
	}
    }
    m = score[0] > score[1] ? score[0] : score[1];
    e0 = exp(score[0] - m);
    e1 = exp(score[1] - m);
    z = e0 + e1;
    if (score[1] > score[0]) {
	snprintf(r.label, sizeof(r.label), "query");
	conf = e1 / z;
    } else {
	snprintf(r.label, sizeof(r.label), "command");
	conf = e0 / z;
    }
    r.matched = 1;
    r.conf = ash_round3(conf);
    free_words(words, nw);
    free(lower);
    return r;
}

static route_t
classical_route(const char *text)
{
    route_t r = rule_label(text);
    if (r.matched)
	return r;
    return nb_predict(text);
}

/* ---------------------------- tinylm --------------------------------- */
static double
sigmoid(double x)
{
    if (x >= 0)
	return 1.0 / (1.0 + exp(-x));
    {
	double e = exp(x);
	return e / (1.0 + e);
    }
}

static route_t
tiny_predict(const char *text)
{
    route_t r;
    char *lower = lower_dup(text ? text : "");
    char **words = NULL;
    int nw = extract_words(lower, &words);
    char *norm;
    strset feats;
    double sum = ASH_TINY_BIAS, p;
    int i, j;
    size_t nl;

    memset(&r, 0, sizeof(r));
    memset(&feats, 0, sizeof(feats));
    snprintf(r.via, sizeof(r.via), "tinylm");
    for (i = 0; i < nw; i++) {
	set_addf(&feats, "w:%s", words[i]);
	if (i + 1 < nw)
	    set_addf(&feats, "b:%s+%s", words[i], words[i + 1]);
    }
    /* norm = re.sub(r"\s+", " ", text.lower()).strip() */
    norm = (char *) malloc(strlen(lower) + 2);
    nl = 0;
    {
	int inspace = 0;
	for (i = 0; lower[i]; i++) {
	    unsigned char c = (unsigned char) lower[i];
	    if (c == ' ' || c == '\t' || c == '\n' || c == '\r' ||
		c == '\v' || c == '\f') {
		if (!inspace && nl)
		    norm[nl++] = ' ';
		inspace = 1;
	    } else {
		norm[nl++] = (char) c;
		inspace = 0;
	    }
	}
	if (nl && norm[nl - 1] == ' ')
	    nl--;
	norm[nl] = '\0';
    }
    for (i = 3; i <= 4; i++) {
	for (j = 0; (size_t) j + i <= nl; j++)
	    set_addf(&feats, "c%d:%.*s", i, i, norm + j);
    }
    for (i = 0; i < feats.n; i++)
	sum += ash_tiny_weights[hash_index(feats.items[i])];
    p = sigmoid(sum);
    r.matched = 1;
    if (p >= 0.5) {
	snprintf(r.label, sizeof(r.label), "query");
	r.conf = ash_round3(p);
    } else {
	snprintf(r.label, sizeof(r.label), "command");
	r.conf = ash_round3(1.0 - p);
    }
    set_free(&feats);
    free(norm);
    free_words(words, nw);
    free(lower);
    return r;
}

static route_t
hybrid_route(const char *text)
{
    route_t c = classical_route(text);
    if (strcmp(c.via, "nb") != 0 || c.conf >= LOW_THRESH)
	return c;                /* keep: rules / high-confidence NB */
    {
	route_t t = tiny_predict(text);
	if (t.conf >= TINY_THRESH) {
	    snprintf(t.via, sizeof(t.via), "tinylm-override");
	    return t;
	}
    }
    return c;                    /* keep classical */
}

/* ------------------------------- CNN --------------------------------- */
static int
cnn_is_query(const char *text)
{
    static int built = 0;
    static int ci[256];
    int enc[ASH_CNN_L];
    double maxact[ASH_CNN_C1];
    double logit[ASH_CNN_FC], m, e0, e1;
    int t, o, i, k, c, j;
    size_t n;
    char *lower = lower_dup(text ? text : "");

    if (!lower)
	return 0;                 /* out of memory: fall back to command */
    if (!built) {
	for (i = 0; i < 256; i++)
	    ci[i] = 0;
	for (i = 0; ash_cnn_alphabet[i]; i++)
	    ci[(unsigned char) ash_cnn_alphabet[i]] = i + 1;
	built = 1;
    }
    /* lower holds only strlen(text)+1 bytes, but the CNN input is a fixed
     * width of ASH_CNN_L padded with zeros.  Reading lower[t] for t >= n
     * used uninitialized heap bytes as character indices, which made the
     * label process-dependent (git status sometimes routed to the agent).
     * Bound the read and zero-pad the rest. */
    n = strlen(lower);
    if (n > ASH_CNN_L)
	n = ASH_CNN_L;
    for (t = 0; t < ASH_CNN_L; t++) {
	unsigned char ch;
	if ((size_t) t >= n) {
	    enc[t] = 0;
	    continue;
	}
	ch = (unsigned char) lower[t];
	enc[t] = ch ? ci[ch] : 0;
    }
    for (o = 0; o < ASH_CNN_C1; o++) {
	double best = -1e30;
	for (t = 0; t < ASH_CNN_L; t++) {
	    double acc = ash_cnn_c1_b[o];
	    for (i = 0; i < ASH_CNN_DIM; i++) {
		for (k = 0; k < ASH_CNN_K; k++) {
		    int j = t + k - (ASH_CNN_K / 2);
		    double v;
		    if (j < 0 || j >= ASH_CNN_L)
			continue;
		    v = ash_cnn_emb[enc[j] * ASH_CNN_DIM + i];
		    if (v < 0)
			v = 0;    /* relu after embedding */
		    acc += ash_cnn_c1_w[(o * ASH_CNN_DIM + i) * ASH_CNN_K + k] * v;
		}
	    }
	    if (acc < 0)
		acc = 0;          /* relu after conv */
	    if (acc > best)
		best = acc;
	}
	maxact[o] = best;         /* max over time */
    }
    for (c = 0; c < ASH_CNN_FC; c++) {
	double s = ash_cnn_fc_b[c];
	for (j = 0; j < ASH_CNN_C1; j++)
	    s += ash_cnn_fc_w[c * ASH_CNN_C1 + j] * maxact[j];
	logit[c] = s;
    }
    m = logit[0] > logit[1] ? logit[0] : logit[1];
    e0 = exp(logit[0] - m);
    e1 = exp(logit[1] - m);
    free(lower);
    return (e1 / (e0 + e1)) >= 0.5;
}

/* --------------------------- honest router --------------------------- */
/* Portable port of tools/honest_router.py.  FNV-1a with a sign bit, a
 * 2**18-bucket bitset for exact feature dedupe, and the compiled weights in
 * oc_honest_router_model.h.  The legacy hybrid+cnn functions above stay
 * available for the parity probe; ash-route below uses this decision. */

static unsigned char honest_seen[OC_HONEST_D / 8];

static uint32_t
honest_hash(const char *f)
{
    uint32_t h = 0x811c9dc5u;
    const unsigned char *p = (const unsigned char *) f;
    while (*p) {
	h ^= *p++;
	h *= 0x01000193u;
    }
    return h;
}

static void
honest_add(double *sum, const char *fmt, ...)
{
    char buf[512];
    va_list ap;
    uint32_t h, idx;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    h = honest_hash(buf);
    idx = h % OC_HONEST_D;
    if (honest_seen[idx >> 3] & (1u << (idx & 7)))
	return;
    honest_seen[idx >> 3] |= (unsigned char) (1u << (idx & 7));
    *sum += oc_honest_weights[idx] * (((h >> 16) & 1) ? 1.0 : -1.0);
}

static int
honest_word_char(unsigned char c)
{
    return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '\'';
}

static int
honest_has_flag(const char *t)
{
    const char *p;
    for (p = t; *p; p++) {
	if (*p != '-')
	    continue;
	if (p != t && !isspace((unsigned char) p[-1]))
	    continue;
	p++;
	if (*p == '-')
	    p++;
	if (*p && (islower((unsigned char) *p) || isdigit((unsigned char) *p)))
	    return 1;
	p--;
    }
    return 0;
}

static int
honest_has_assign(const char *t)
{
    const char *p = t;
    if (!((*p >= 'a' && *p <= 'z') || *p == '_'))
	return 0;
    for (p++; *p && *p != '='; p++)
	if (!((*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '_'))
	    return 0;
    return *p == '=';
}

static int
honest_strong_shell(const char *t)
{
    return strchr(t, '|') || strstr(t, "&&") || strstr(t, "||") ||
	   strchr(t, ';') || strchr(t, '>') || strchr(t, '<') ||
	   strstr(t, "$(") || strchr(t, '$') || strchr(t, '`') ||
	   strstr(t, "{{") || honest_has_flag(t) || honest_has_assign(t);
}

static int
honest_open_phrase(const char *t)
{
    static const char *const P[] = {
	"please ", "can you ", "could you ", "would you ", "how ", "what ",
	"why ", "when ", "where ", "who ", "are you ", "is it ", "do you ",
	"does ", "did ", "tell me ", "help me ", "i need ", "i want ",
	"we need ", "let me ", "may i ", NULL
    };
    int i;
    size_t n;
    for (i = 0; P[i]; i++) {
	n = strlen(P[i]) - 1;	/* drop the trailing space */
	/* Python uses \b: an apostrophe after "what" is a word boundary. */
	if (!strncmp(t, P[i], n) &&
	    (!t[n] || !(isalnum((unsigned char) t[n]) || t[n] == '_')))
	    return 1;
    }
    return 0;
}

static int
honest_label_colon(const char *t)
{
    int i;
    if (!(*t >= 'A' && *t <= 'Z') && !(*t >= 'a' && *t <= 'z'))
	return 0;
    for (i = 1; i <= 25 && t[i]; i++) {
	if (t[i] == ':')
	    return 1;
	if (!(isalpha((unsigned char) t[i]) || t[i] == ' '))
	    return 0;
    }
    return 0;
}

static const char *const HONEST_KNOWN_CMDS[] = {
    "echo", "git", "ls", "cd", "cp", "mv", "rm", "mkdir", "cat", "head",
    "tail", "grep", "find", "awk", "sed", "jq", "curl", "wget", "ssh",
    "sudo", "make", "cmake", "go", "python", "python3", "pip", "cargo",
    "docker", "kubectl", "brew", "npm", "node", "test", "pwd", "who",
    "whoami", "env", "export", "source", "printf", "true", "false", NULL
};

static const char *const HONEST_REQUEST_VERBS[] = {
    "commit", "clean", "delete", "remove", "rename", "undo", "force",
    "block", "track", "diagnose", "explain", "summarize", "compare",
    "search", "list", "find", "reboot", "uninstall", "remind", "report",
    "merge", "build", "fix", "update", "check", NULL
};

static const char *const HONEST_FUNCTION_WORDS[] = {
    "a", "an", "the", "to", "of", "and", "or", "that", "with", "is", "are",
    "was", "were", "for", "from", "this", "it", "you", "your", "not", "no",
    "if", "then", "else", "when", "while", "note", "sure", "back", "all",
    "up", "into", "out", "on", "at", "by", "as", "be", "been", "being",
    "do", "does", "did", "have", "has", "had", "will", "would", "can",
    "could", "should", "may", "might", "must", "any", "some", "each",
    "which", "who", "whom", "whose", "what", "where", "why", "how", NULL
};

static int
honest_in_list(const char *const *list, const char *w)
{
    int i;
    for (i = 0; list[i]; i++)
	if (!strcmp(list[i], w))
	    return 1;
    return 0;
}

static int
honest_rule_decision(const char *lower)
{
    const char *t = lower;
    char first[64];
    size_t n, len;
    int i, function_words = 0, known_first = 0;

    while (*t && isspace((unsigned char) *t))
	t++;
    if (*t == '?')
	return 1;
    if (*t == '!')
	return 0;
    if (honest_strong_shell(t))
	return 0;
    if (!strncmp(t, "echo", 4) && !honest_word_char(t[4]))
	return 0;
    if (honest_open_phrase(t))
	return 1;
    if (honest_label_colon(t) && !strchr(t, '/') && !strchr(t, '='))
	return 1;

    n = 0;
    while (honest_word_char((unsigned char) t[n]) && n < sizeof(first) - 1) {
	first[n] = t[n];
	n++;
    }
    first[n] = '\0';
    known_first = n && honest_in_list(HONEST_KNOWN_CMDS, first);
    if (n && honest_in_list(HONEST_REQUEST_VERBS, first))
	return 1;
    len = strlen(t);
    if (len >= 6 && !strncmp(t + len - 6, "please", 6) && !known_first)
	return 1;

    for (i = 0; t[i]; i++) {
	if (!honest_word_char((unsigned char) t[i]))
	    continue;
	n = 0;
	while (honest_word_char((unsigned char) t[i + n]) && n < 64) {
	    first[n] = t[i + n];
	    n++;
	}
	first[n] = '\0';
	if (honest_in_list(HONEST_FUNCTION_WORDS, first))
	    function_words++;
	i += n;
    }
    if (function_words >= 2 && !strchr(t, '/') && !strchr(t, '=')
	    && !known_first)
	return 1;
    return -1;
}

static double
honest_score(const char *lower)
{
    char norm[401];
    char **words = NULL;
    int nw = 0, cap = 0, i, j, n, nl = 0, inspace = 0;
    const char *p;
    double sum = OC_HONEST_INTERCEPT;

    memset(honest_seen, 0, sizeof(honest_seen));
    /* words = re.findall(r"[a-z0-9']+", lower[:800])[:150] */
    for (p = lower; *p && p - lower < 800 && nw < 150;) {
	const char *s;
	size_t l;
	while (*p && p - lower < 800 && !honest_word_char((unsigned char) *p))
	    p++;
	if (!*p || p - lower >= 800)
	    break;
	s = p;
	while (*p && p - lower < 800 && honest_word_char((unsigned char) *p))
	    p++;
	l = (size_t) (p - s);
	if (nw == cap) {
	    cap = cap ? cap * 2 : 32;
	    words = (char **) realloc(words, (size_t) cap * sizeof(char *));
	}
	if (!words)
	    return sum;
	words[nw++] = ash_strndup(s, l);
    }
    /* norm = re.sub(r"\s+", " ", lower)[:400] */
    for (p = lower; *p && nl < 400; p++) {
	if (isspace((unsigned char) *p)) {
	    if (!inspace)
		norm[nl++] = ' ';
	    inspace = 1;
	} else {
	    norm[nl++] = *p;
	    inspace = 0;
	}
    }
    if (nl && norm[nl - 1] == ' ')
	nl--;
    norm[nl] = '\0';

    for (i = 0; i < nw; i++) {
	honest_add(&sum, "w:%s", words[i]);
	if (i + 1 < nw)
	    honest_add(&sum, "b:%s+%s", words[i], words[i + 1]);
	if (i + 2 < nw)
	    honest_add(&sum, "g:%s+%s+%s", words[i], words[i + 1], words[i + 2]);
    }
    for (n = 3; n <= 5; n++)
	for (j = 0; j + n <= nl; j++)
	    honest_add(&sum, "c%d:%.*s", n, n, norm + j);
    if (nw) {
	honest_add(&sum, "first:%s", words[0]);
	honest_add(&sum, "first2:%s+%s", words[0],
		   nw > 1 ? words[1] : "");
	for (i = 0; i < nw && i < 3; i++)
	    honest_add(&sum, "pos%d:%s", i, words[i]);
    }
    if (strchr(lower, '|')) honest_add(&sum, "@0");
    if (strstr(lower, "&&")) honest_add(&sum, "@1");
    if (strchr(lower, ';')) honest_add(&sum, "@2");
    if (strchr(lower, '>') || strchr(lower, '<')) honest_add(&sum, "@3");
    if (strchr(lower, '$')) honest_add(&sum, "@4");
    if (strchr(lower, '`') || strstr(lower, "$(")) honest_add(&sum, "@5");
    if (honest_has_flag(lower)) honest_add(&sum, "@6");
    if (strchr(lower, '/')) honest_add(&sum, "@7");
    if (honest_has_assign(lower)) honest_add(&sum, "@8");
    if (strchr(lower, '*')) honest_add(&sum, "@9");
    if (strchr(lower, '?')) honest_add(&sum, "@10");
    if (strchr(lower, '\'') || strchr(lower, '"')) honest_add(&sum, "@11");
    if (strchr(lower, '(') || strchr(lower, ')')) honest_add(&sum, "@12");
    if (strpbrk(lower, "{}[]")) honest_add(&sum, "@13");
    if (strchr(lower, '\n')) honest_add(&sum, "@14");
    if (strchr(lower, '\t')) honest_add(&sum, "@15");
    if (strchr(lower, ':')) honest_add(&sum, "@16");
    if (strchr(lower, ',')) honest_add(&sum, "@17");
    if (strchr(lower, '.')) honest_add(&sum, "@18");
    if (strchr(lower, '-')) honest_add(&sum, "@19");
    if (strchr(lower, '=')) honest_add(&sum, "@20");
    if (strchr(lower, '~')) honest_add(&sum, "@21");
    if (*lower && isalpha((unsigned char) *lower) &&
	*lower >= 'A' && *lower <= 'Z')
	honest_add(&sum, "@22");
    honest_add(&sum, "@64");
    honest_add(&sum, "@%d", 65 + (int) (strlen(lower) / 10 > 120 ? 120 :
					  strlen(lower) / 10));
    honest_add(&sum, "@%d", 190 + (nw > 20 ? 20 : nw));
    honest_add(&sum, strchr(lower, '?') ? "@300-q" : "@300-nq");
    n = (int) strlen(lower);
    while (n > 0 && isspace((unsigned char) lower[n - 1]))
	n--;
    honest_add(&sum, n > 0 && lower[n - 1] == '?' ? "@301-endq" : "@301-noendq");
    if (honest_open_phrase(lower))
	honest_add(&sum, "@306-nl-open");
    if (honest_strong_shell(lower))
	honest_add(&sum, "@308-shell");

    for (i = 0; i < nw; i++) {
	if (words[i])
	    free(words[i]);
    }
    free(words);
    return sum;
}

route_t
ash_honest_parts(const char *text)
{
    route_t r;
    char *lower = lower_dup(text ? text : "");
    int forced;
    memset(&r, 0, sizeof(r));
    if (!lower) {
	snprintf(r.label, sizeof(r.label), "command");
	snprintf(r.via, sizeof(r.via), "honest-rule");
	r.conf = 1.0;
	r.matched = 1;
	return r;
    }
    forced = honest_rule_decision(lower);
    if (forced >= 0) {
	snprintf(r.label, sizeof(r.label), "%s", forced ? "query" : "command");
	snprintf(r.via, sizeof(r.via), "honest-rule");
	r.conf = 1.0;
    } else {
	double score = honest_score(lower);
	double p = sigmoid(score);
	int query = score >= OC_HONEST_THRESHOLD;
	snprintf(r.label, sizeof(r.label), "%s", query ? "query" : "command");
	snprintf(r.via, sizeof(r.via), "honest-model");
	r.conf = ash_round3(query ? p : 1.0 - p);
    }
    r.matched = 1;
    free(lower);
    return r;
}

char *
ash_honest_route(const char *text)
{
    route_t r = ash_honest_parts(text);
    char *buf = (char *) malloc(256);
    if (!buf)
	return NULL;
    snprintf(buf, 256,
	     "{\"label\":\"%s\",\"confidence\":%.3f,\"via\":\"%s\","
	     "\"hybrid\":\"%s\",\"cnn\":\"command\"}",
	     r.label, r.conf, r.via, r.label);
    return buf;
}

/* ---------------------------- public API ----------------------------- */
void
ash_router_parts(const char *text, char *label, size_t lcap,
		 double *conf, char *via, size_t vcap)
{
    route_t h = hybrid_route(text);
    int cnn_query = cnn_is_query(text);
    if (cnn_query)
	snprintf(label, lcap, "query");
    else
	snprintf(label, lcap, "%s", h.label);
    *conf = h.conf;
    snprintf(via, vcap, "hybrid+cnn");
}

static void
fmt_conf(double c, char *out, size_t cap)
{
    snprintf(out, cap, "%.3f", c);
    {
	size_t k = strlen(out);
	while (k > 1 && out[k - 1] == '0' && out[k - 2] != '.')
	    out[--k] = '\0';
    }
}

char *
ash_router_route(const char *text)
{
    route_t h = hybrid_route(text);
    int cnn_query = cnn_is_query(text);
    char final[16], cbuf[32];
    char *buf = (char *) malloc(256);
    if (!buf)
	return NULL;
    if (cnn_query)
	snprintf(final, sizeof(final), "query");
    else
	snprintf(final, sizeof(final), "%s", h.label);
    fmt_conf(h.conf, cbuf, sizeof(cbuf));
    snprintf(buf, 256,
	     "{\"label\":\"%s\",\"confidence\":%s,\"via\":\"hybrid+cnn\","
	     "\"hybrid\":\"%s\",\"cnn\":\"%s\"}",
	     final, cbuf, h.label, cnn_query ? "query" : "command");
    return buf;
}
