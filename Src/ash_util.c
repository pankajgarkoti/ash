/* ash_util.c - small allocation-owning helpers shared by the ash modules.
 * Pure libc. Every char* returned here is malloc'd and owned by the caller.
 */
#include "ash_port.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

char *
ash_strdup(const char *s)
{
    size_t n;
    char *p;
    if (!s)
	return NULL;
    n = strlen(s) + 1;
    p = (char *) malloc(n);
    if (p)
	memcpy(p, s, n);
    return p;
}

char *
ash_strndup(const char *s, size_t n)
{
    char *p = (char *) malloc(n + 1);
    if (!p)
	return NULL;
    memcpy(p, s, n);
    p[n] = '\0';
    return p;
}

char *
ash_env(const char *name)
{
    const char *v = getenv(name);
    return v ? ash_strdup(v) : NULL;
}

int
ash_env_on(const char *name)
{
    char *v = ash_env(name);
    int on = 0;
    if (v) {
	if (!strcmp(v, "1") || !strcasecmp(v, "true") ||
	    !strcasecmp(v, "yes") || !strcasecmp(v, "on"))
	    on = 1;
	free(v);
    }
    return on;
}

long long
ash_now_ms(void)
{
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return ((long long) tv.tv_sec * 1000) + (tv.tv_usec / 1000);
}

char *
ash_now_iso(char *out, size_t cap)
{
    struct timeval tv;
    struct tm tm;
    char base[64], off[16];

    gettimeofday(&tv, NULL);
    localtime_r(&tv.tv_sec, &tm);
    strftime(base, sizeof(base), "%Y-%m-%dT%H:%M:%S", &tm);
    strftime(off, sizeof(off), "%z", &tm);
    /* %z is +HHMM; insert the colon the way isoformat() prints it. */
    if (strlen(off) == 5) {
	char cooked[8];
	cooked[0] = off[0]; cooked[1] = off[1]; cooked[2] = off[2];
	cooked[3] = ':'; cooked[4] = off[3]; cooked[5] = off[4];
	cooked[6] = '\0';
	snprintf(out, cap, "%s.%03lld%s", base,
		 (long long) (tv.tv_usec / 1000), cooked);
    } else {
	snprintf(out, cap, "%s.%03lld", base,
		 (long long) (tv.tv_usec / 1000));
    }
    return out;
}

void
ash_buf_add(char **buf, size_t *len, size_t *cap, const char *fmt, ...)
{
    va_list ap, ap2;
    int need;

    va_start(ap, fmt);
    va_copy(ap2, ap);
    need = vsnprintf(NULL, 0, fmt, ap2);
    va_end(ap2);
    if (need < 0) {
	va_end(ap);
	return;
    }
    if (*len + (size_t) need + 1 > *cap) {
	size_t ncap = (*cap ? *cap : 256);
	char *nb;
	while (ncap < *len + (size_t) need + 1)
	    ncap *= 2;
	nb = (char *) realloc(*buf, ncap);
	if (!nb) {
	    va_end(ap);
	    return;
	}
	*buf = nb;
	*cap = ncap;
    }
    vsnprintf(*buf + *len, *cap - *len, fmt, ap);
    va_end(ap);
    *len += (size_t) need;
    (*buf)[*len] = '\0';
}

char *
ash_json_escape(const char *s)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    const unsigned char *p = (const unsigned char *) (s ? s : "");

    for (; *p; p++) {
	switch (*p) {
	case '"':  ash_buf_add(&buf, &len, &cap, "\\\""); break;
	case '\\': ash_buf_add(&buf, &len, &cap, "\\\\"); break;
	case '\n': ash_buf_add(&buf, &len, &cap, "\\n");  break;
	case '\r': ash_buf_add(&buf, &len, &cap, "\\r");  break;
	case '\t': ash_buf_add(&buf, &len, &cap, "\\t");  break;
	case '\b': ash_buf_add(&buf, &len, &cap, "\\b");  break;
	case '\f': ash_buf_add(&buf, &len, &cap, "\\f");  break;
	default:
	    if (*p < 0x20)
		ash_buf_add(&buf, &len, &cap, "\\u%04x", (unsigned) *p);
	    else
		ash_buf_add(&buf, &len, &cap, "%c", *p);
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
ash_one_line(const char *s)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    const char *p = s ? s : "";

    for (; *p; p++) {
	if (*p == '\\') {
	    ash_buf_add(&buf, &len, &cap, "\\\\");
	} else if (*p == '\r') {
	    if (p[1] == '\n')
		p++;
	    ash_buf_add(&buf, &len, &cap, "\\n");
	} else if (*p == '\n') {
	    ash_buf_add(&buf, &len, &cap, "\\n");
	} else {
	    ash_buf_add(&buf, &len, &cap, "%c", *p);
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
ash_unline(const char *s)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    const char *p = s ? s : "";

    while (*p) {
	if (*p == '\\' && p[1] == 'n') {
	    ash_buf_add(&buf, &len, &cap, "\n");
	    p += 2;
	} else if (*p == '\\' && p[1] == '\\') {
	    ash_buf_add(&buf, &len, &cap, "\\");
	    p += 2;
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

/* Recognise the UTF-8 encodings of the typographic dashes ash forbids. */
static int
ash_is_dash(const unsigned char *p, int *adv)
{
    if (p[0] == 0xE2 && p[1] == 0x80 && p[2] >= 0x92 && p[2] <= 0x95) {
	*adv = 3;
	return 1;
    }
    if (p[0] == 0xEF && p[1] == 0xB9 && p[2] == 0xA3) {
	*adv = 3;
	return 1;
    }
    return 0;
}

char *
ash_plain_text(const char *s)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    const unsigned char *p = (const unsigned char *) (s ? s : "");

    while (*p) {
	int adv;
	if (ash_is_dash(p, &adv)) {
	    /* Trim the whitespace the regex "\s*" would have consumed. */
	    while (len && (buf[len - 1] == ' ' || buf[len - 1] == '\t'))
		len--;
	    if (len)
		buf[len] = '\0';
	    ash_buf_add(&buf, &len, &cap, ", ");
	    p += adv;
	    while (*p == ' ' || *p == '\t')
		p++;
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

/* Case-insensitive substring search, so no GNU-only strcasestr is needed. */
static char *
ci_find(const char *hay, const char *needle)
{
    size_t n = strlen(needle);
    const char *p;
    if (!n)
	return NULL;
    for (p = hay; *p; p++)
	if (!strncasecmp(p, needle, n))
	    return (char *) p;
    return NULL;
}

/* Harness closing markers only. Known harness names and any closing tag with
 * a colon id, such as </think:6124c78e>, count. Literal XML in an answer,
 * for example </item>, is left alone. */
int
ash_harness_close(const char *p)
{
    static const char *names[] = { "think", "parameter", "manager",
				   "analysis", "antArtifact", NULL };
    const char *e, *q, *colon = NULL;
    size_t len;
    int i;

    if (p[0] != '<' || p[1] != '/')
	return 0;
    q = p + 2;
    if (!((*q >= 'a' && *q <= 'z') || (*q >= 'A' && *q <= 'Z')))
	return 0;
    e = strchr(q, '>');
    if (!e)
	e = q + strlen(q);
    for (; q < e; q++) {
	if (*q == ':') {
	    colon = q;
	    break;
	}
	if (*q == ' ' || *q == '\t' || *q == '\r')
	    break;
    }
    len = (size_t) (q - (p + 2));
    for (i = 0; names[i]; i++)
	if (strlen(names[i]) == len &&
	    !strncasecmp(p + 2, names[i], len))
	    return 1;
    return colon != NULL;
}

/* Harness reasoning OPENING markers, the other half of the leak. Model text
 * arrives as <think:6124c78e>Lets check, or as an HTML comment form with a
 * trailing --> . Match the known harness names only: literal XML such as
 * <item> or <!-- a note --> in an answer is not a harness marker. */
int
ash_harness_open(const char *p)
{
    static const char *names[] = { "think", "parameter", "manager",
				   "analysis", "antArtifact", NULL };
    const char *q, *name;
    size_t len;
    int i;

    if (!p || p[0] != '<' || p[1] == '/')
	return 0;
    q = p + 1;
    if (q[0] == '!' && q[1] == '-' && q[2] == '-') {
	q += 3;
	while (*q == ' ' || *q == '\t')
	    q++;
    }
    if (!((*q >= 'a' && *q <= 'z') || (*q >= 'A' && *q <= 'Z')))
	return 0;
    name = q;
    while ((*q >= 'a' && *q <= 'z') || (*q >= 'A' && *q <= 'Z'))
	q++;
    len = (size_t) (q - name);
    for (i = 0; names[i]; i++)
	if (strlen(names[i]) == len && !strncasecmp(name, names[i], len))
	    return 1;
    return 0;
}

/* One definition of a protocol-like line, shared by the first and second
 * hygiene passes. Only a line that STARTS with a tag is dropped; prose that
 * merely mentions a tag is left alone. */
static int
protocol_line(const char *det)
{
    static const char *tags[] = { "propose:", "state:", "reply:" };
    int i;
    for (i = 0; i < 3; i++)
	if (!strncasecmp(det, tags[i], strlen(tags[i])))
	    return 1;
    return !strcasecmp(det, "done");
}

/* Display hygiene only. A model sometimes leaks harness markup into its own
 * answer, for example "done.</think:6124c78e>propose: true". The transcript row, the
 * provider messages array and the executed command bytes keep the raw text;
 * only the text shown in the pane is cleaned here. The same pass is used for
 * reply and action bodies so the two surfaces cannot drift.
 *
 * Drop whole lines that begin with a protocol tag or a bare done. On other
 * lines cut harness closing tags, with or without a '>', and cut a trailing
 * boolean tag such as "propose: true". A tag revealed by that cut is then
 * checked again, so "Answer</think:6124c78e>reply: stock" does not show a second
 * protocol line. Literal XML and prose that merely mentions propose are left
 * alone. Answer text and line order are otherwise preserved. */
char *
ash_clean_display_reply(const char *s)
{
    static const char *tags[] = { "propose:", "state:", "reply:" };
    char *buf = NULL;
    size_t len = 0, cap = 0;
    const char *p = s ? s : "";

    while (*p) {
	const char *e = strchr(p, '\n');
	size_t n = e ? (size_t) (e - p) : strlen(p);
	char *line = ash_strndup(p, n);
	char *det = ash_strndup(p, n);
	size_t a = 0, b = n;
	int drop = 0, changed = 0, tag_cut = 0, i;

	if (!line || !det) {
	    free(line);
	    free(det);
	    break;
	}
	while (a < b && (det[a] == ' ' || det[a] == '\t' || det[a] == '\r'))
	    a++;
	while (b > a && (det[b - 1] == ' ' || det[b - 1] == '\t' ||
			 det[b - 1] == '\r'))
	    b--;
	det[b] = '\0';
	memmove(det, det + a, b - a + 1);
	drop = protocol_line(det);

	if (!drop) {
	    char *q = line;
	    while ((q = strchr(q, '<')) != NULL) {
		char *gt;
		/* An opening reasoning marker starts a leak: cut it and every
		 * narrative byte after it on that line. */
		if (ash_harness_open(q)) {
		    *q = '\0';
		    changed = 1;
		    tag_cut = 1;
		    break;
		}
		if (!ash_harness_close(q)) {
		    q++;
		    continue;
		}
		gt = strchr(q, '>');
		if (gt)
		    memmove(q, gt + 1, strlen(gt + 1) + 1);
		else
		    *q = '\0';
		changed = 1;
		tag_cut = 1;
	    }
	    for (i = 0; i < 3; i++) {
		char *t = ci_find(line, tags[i]);
		if (!t)
		    continue;
		{
		    char *v = t + strlen(tags[i]);
		    while (*v == ' ' || *v == '\t')
			v++;
		    if ((!strncasecmp(v, "true", 4) &&
			 (v[4] == '\0' || v[4] == '\r')) ||
			(!strncasecmp(v, "false", 5) &&
			 (v[5] == '\0' || v[5] == '\r'))) {
			*t = '\0';
			changed = 1;
		    }
		}
	    }
	    /* A harness cut is the boundary of the model's leak: anything
	     * after it that looks like a protocol tag is fragment, not prose.
	     * Ordinary "you can propose: a change" has no such cut. */
	    if (tag_cut) {
		char *first = NULL;
		for (i = 0; i < 3; i++) {
		    char *t = ci_find(line, tags[i]);
		    if (t && (!first || t < first))
			first = t;
		}
		if (first) {
		    *first = '\0';
		    changed = 1;
		}
	    }
	    if (changed) {
		size_t k = strlen(line);
		while (k && (line[k - 1] == ' ' || line[k - 1] == '\t' ||
			     line[k - 1] == '\r'))
		    line[--k] = '\0';
	    }
	    /* A cut can expose a protocol tag at the start of the line. */
	    if (changed) {
		char *d2 = ash_strdup(line);
		if (d2) {
		    size_t s = 0, e2 = strlen(d2);
		    while (s < e2 && (d2[s] == ' ' || d2[s] == '\t'))
			s++;
		    while (e2 > s && (d2[e2 - 1] == ' ' ||
				      d2[e2 - 1] == '\t'))
			e2--;
		    d2[e2] = '\0';
		    memmove(d2, d2 + s, e2 - s + 1);
		    if (protocol_line(d2))
			drop = 1;
		    free(d2);
		}
	    }
	}
	if (!drop && (*line || n == 0))
	    ash_buf_add(&buf, &len, &cap, "%s\n", line);
	free(line);
	free(det);
	p = e ? e + 1 : p + n;
	if (!e)
	    break;
    }
    if (len && buf[len - 1] == '\n')
	buf[--len] = '\0';
    if (!buf) {
	buf = (char *) malloc(1);
	if (buf)
	    buf[0] = '\0';
    }
    return buf;
}

/* Action bodies go through exactly the same display hygiene as replies. The
 * raw provider text and byte-exact propose commands never use this helper. */
char *
ash_clean_display_text(const char *s)
{
    return ash_clean_display_reply(s);
}

/* A stock non-answer is a line that says nothing ran or waits for a new
 * request. Folding through the reply key makes the match case, punctuation
 * and whitespace insensitive without inspecting the query. It does not
 * classify the task and never blocks a real answer. */
int
ash_is_stock_non_answer(const char *s)
{
    static const char *phrases[] = {
	"no command ran", "no commands ran", "no command was run",
	"no command was executed", "no tool ran", "no tool call ran",
	"ready for the next request", "waiting for your next request",
	"awaiting your next request", NULL
    };
    char *key = ash_reply_key(s ? s : "");
    int i, hit = 0;
    if (!key)
	return 0;
    for (i = 0; phrases[i] && !hit; i++) {
	char *pk = ash_reply_key(phrases[i]);
	if (pk && strstr(key, pk))
	    hit = 1;
	free(pk);
    }
    free(key);
    return hit;
}

char *
ash_reply_key(const char *s)
{
    char *plain = ash_plain_text(s ? s : "");
    char *out = (char *) malloc(strlen(plain) + 1);
    size_t i, k = 0;
    if (!out) {
	free(plain);
	return NULL;
    }
    for (i = 0; plain[i]; i++) {
	unsigned char c = (unsigned char) plain[i];
	if (c >= 'A' && c <= 'Z')
	    c = (unsigned char) (c - 'A' + 'a');
	if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))
	    out[k++] = (char) c;
    }
    out[k] = '\0';
    free(plain);
    return out;
}

double
ash_round3(double x)
{
    double y = x * 1000.0;
    double f = floor(y);
    double frac = y - f;
    double r;
    if (frac > 0.5)
	r = f + 1.0;
    else if (frac < 0.5)
	r = f;
    else
	r = (fmod(f, 2.0) == 0.0) ? f : f + 1.0;
    return r / 1000.0;
}

int
ash_atoi_bounded(const char *s, int lo, int hi, int dflt)
{
    char *end;
    long v;
    if (!s || !*s)
	return dflt;
    v = strtol(s, &end, 10);
    if (*end != '\0')
	return dflt;
    if (v < lo)
	return lo;
    if (v > hi)
	return hi;
    return (int) v;
}

/* The zsh glue (ash_native.c) installs an in-process executor here. The
 * standalone unit harness never does, so it keeps the portable fork path. */
static ash_exec_hook_fn ash_exec_hook = NULL;

void
ash_set_exec_hook(ash_exec_hook_fn fn)
{
    ash_exec_hook = fn;
}

/* Foreground command runner. In zsh this dispatches to the in-process hook;
 * otherwise it is the bounded /bin/sh -c fallback. Blocks SIGCHLD while
 * waiting so zsh's job reaper cannot consume the child's status first. */
int
ash_run_command(const char *cmd, char *out, size_t cap, int timeout_s)
{
    int fds[2];
    pid_t pid;
    sigset_t set, oldset;
    struct timespec deadline, now;
    size_t len = 0;
    int done = 0, killed = 0, status = 0, rc = -1;
    char tmp[4096];

    if (out && cap)
	out[0] = '\0';
    if (!cmd || !*cmd)
	return -1;
    if (ash_exec_hook)
	return ash_exec_hook(cmd, out, cap, timeout_s);
    if (pipe(fds) < 0)
	return -1;
    fcntl(fds[0], F_SETFL, fcntl(fds[0], F_GETFL, 0) | O_NONBLOCK);
    sigemptyset(&set);
    sigaddset(&set, SIGCHLD);
    sigprocmask(SIG_BLOCK, &set, &oldset);
    pid = fork();
    if (pid == 0) {
	int nullfd = open("/dev/null", O_RDONLY);
	sigprocmask(SIG_SETMASK, &oldset, NULL);
	dup2(fds[1], 1);
	dup2(fds[1], 2);
	close(fds[0]);
	close(fds[1]);
	if (nullfd >= 0) {
	    dup2(nullfd, 0);
	    if (nullfd > 2)
		close(nullfd);
	}
	execlp("sh", "sh", "-c", cmd, (char *) NULL);
	_exit(127);
    }
    if (pid < 0) {
	close(fds[0]); close(fds[1]);
	sigprocmask(SIG_SETMASK, &oldset, NULL);
	return -1;
    }
    close(fds[1]);
    clock_gettime(CLOCK_MONOTONIC, &deadline);
    deadline.tv_sec += (timeout_s > 0 ? timeout_s : 20);
    while (!done) {
	ssize_t r;
	struct pollfd pfd;
	while ((r = read(fds[0], tmp, sizeof(tmp))) > 0) {
	    if (out && len + (size_t) r < cap - 1) {
		memcpy(out + len, tmp, (size_t) r);
		len += (size_t) r;
		out[len] = '\0';
	    }
	}
	if (waitpid(pid, &status, WNOHANG) == pid) {
	    done = 1;
	    break;
	}
	clock_gettime(CLOCK_MONOTONIC, &now);
	if (now.tv_sec > deadline.tv_sec ||
	    (now.tv_sec == deadline.tv_sec && now.tv_nsec >= deadline.tv_nsec)) {
	    kill(pid, SIGKILL);
	    waitpid(pid, &status, 0);
	    killed = 1;
	    done = 1;
	    break;
	}
	pfd.fd = fds[0]; pfd.events = POLLIN; pfd.revents = 0;
	poll(&pfd, 1, 50);
    }
    for (;;) {
	ssize_t r = read(fds[0], tmp, sizeof(tmp));
	if (r <= 0)
	    break;
	if (out && len + (size_t) r < cap - 1) {
	    memcpy(out + len, tmp, (size_t) r);
	    len += (size_t) r;
	    out[len] = '\0';
	}
    }
    close(fds[0]);
    sigprocmask(SIG_SETMASK, &oldset, NULL);
    if (!killed && WIFEXITED(status))
	rc = WEXITSTATUS(status);
    return rc;
}

/* ------------------------------------------------------------------ */
/* Append-only provider transcript.                                      */
/*                                                                      */
/* Owner 2 Dec (turns fix): the flat, re-rendered user string broke      */
/* provider input caching because its prefix changed on every turn. The   */
/* history is now an ordered messages ARRAY. Earlier elements are stored  */
/* once, verbatim, and never rewritten: the serialized bytes of the first */
/* N elements are byte-identical on turn N+1, so the input cache hits.    */
/* ------------------------------------------------------------------ */
void
ash_messages_init(ash_messages_t *m)
{
    if (!m)
	return;
    memset(m, 0, sizeof(*m));
}

int
ash_messages_add(ash_messages_t *m, const char *role, const char *content)
{
    ash_message_t *it;
    if (!m)
	return -1;
    if (m->n == m->cap) {
	int ncap = m->cap ? m->cap * 2 : 16;
	ash_message_t *ni = (ash_message_t *)
	    realloc(m->items, (size_t) ncap * sizeof(*ni));
	if (!ni)
	    return -1;
	m->items = ni;
	m->cap = ncap;
    }
    it = &m->items[m->n];
    snprintf(it->role, sizeof(it->role), "%s", role ? role : "user");
    it->content = ash_strdup(content ? content : "");
    if (!it->content)
	return -1;
    m->n++;
    return 0;
}

void
ash_messages_free(ash_messages_t *m)
{
    int i;
    if (!m)
	return;
    for (i = 0; i < m->n; i++)
	free(m->items[i].content);
    free(m->items);
    memset(m, 0, sizeof(*m));
}

/* ------------------------------------------------------------------ */
/* Plain command output capture.                                        */
/*                                                                      */
/* Pure libc, no zsh headers: the same code compiles into Src/zsh and    */
/* the standalone unit harness. A plain command's fd 1 and fd 2 are      */
/* redirected to two anonymous memfds for exactly one command, then      */
/* restored and the RAW bytes replayed to the owner. Only the bounded   */
/* text reaches the transcript and the provider array, with real bytes.  */
/*                                                                      */
/* Live/streaming and interactive/TUI programs are deliberately opaque:  */
/* they are NEVER redirected, so they keep their own tty and no screen    */
/* bytes or unbounded streams can reach a transcript. They contribute a   */
/* short explicit marker instead.                                        */
/* ------------------------------------------------------------------ */

#define ASH_TRUNC_MARK "[ash: output truncated to 8192 chars]"
#define ASH_LIVE_MARK "[ash: live/streaming command, output not captured]"
#define ASH_INTERACTIVE_MARK "[ash: interactive program, screen bytes not captured]"

static int   cap_mode = ASH_CAP_PLAIN;
static int   cap_active = 0;    /* fd 1/2 are redirected to the memfds     */
static int   cap_engaged = 0;   /* outermost begin still owes its end      */
static int   cap_depth = 0;     /* outstanding begin/end pairs             */
static int   cap_saved_out = -1, cap_saved_err = -1;
static int   cap_out_fd = -1, cap_err_fd = -1;

/* Anonymous RAM-backed capture: no path, no disk I/O, nothing to unlink.
 * MFD_CLOEXEC keeps the buffer out of forked children; zsh's own exec path
 * clears FD_CLOEXEC when it intentionally passes a redirection on. */
#ifndef MFD_CLOEXEC
#define MFD_CLOEXEC 0x0001U
#endif
static int
cap_memfd(void)
{
#ifdef SYS_memfd_create
    return (int) syscall(SYS_memfd_create, "ash-capture", MFD_CLOEXEC);
#else
    return -1;
#endif
}

/* True between the outermost ash_capture_begin() and its matching end.
 * The exec.c command-string seam uses this to keep zsh from exec'ing the
 * last external command, which would skip the end hook entirely.  A nested
 * begin leaves this set until the outer end actually restores fd 1/2. */
int
ash_capture_active(void)
{
    return cap_engaged;
}

static int
str_in(const char *s, const char *const *list)
{
    int i;
    for (i = 0; list[i]; i++)
	if (!strcmp(s, list[i]))
	    return 1;
    return 0;
}

/* First program token: lowercase it, skip env assignments and wrappers,
 * strip any leading path, and stop at the first shell metacharacter. */
static void
first_program(const char *cmd, char *out, size_t cap)
{
    static const char *const wrappers[] = {
	"sudo", "env", "command", "nohup", "nice", "time", NULL
    };
    char lower[ASH_MAX_TEXT + 1];
    char *p, *q;
    size_t n;

    snprintf(lower, sizeof(lower), "%s", cmd ? cmd : "");
    for (p = lower; *p; p++)
	if (*p >= 'A' && *p <= 'Z')
	    *p = (char) (*p - 'A' + 'a');
    p = lower;
    out[0] = '\0';
    for (;;) {
	while (*p == ' ' || *p == '\t')
	    p++;
	if (!*p || strchr("|&;<>()", *p))
	    return;
	q = p;
	while (*q && *q != ' ' && *q != '\t' && !strchr("|&;<>()", *q))
	    q++;
	{
	    char save = *q;
	    char tok[256];
	    char *slash;
	    *q = '\0';
	    snprintf(tok, sizeof(tok), "%s", p);
	    *q = save;
	    /* skip VAR=value assignments */
	    if (strchr(tok, '=') && tok[0] != '-')
		{ p = q; continue; }
	    slash = strrchr(tok, '/');
	    p = slash ? slash + 1 : tok;
	    /* skip wrapper prefixes such as sudo/env/nohup */
	    if (str_in(p, wrappers))
		{ p = q; continue; }
	    n = strlen(p);
	    if (n >= cap)
		n = cap - 1;
	    memcpy(out, p, n);
	    out[n] = '\0';
	    return;
	}
    }
}

/* Token-based flag match, so `file` does not match `-f`. */
static int
has_flag(const char *cmd, const char *flag)
{
    char lower[ASH_MAX_TEXT + 1];
    char *save = NULL, *tok;
    size_t fl = strlen(flag);
    snprintf(lower, sizeof(lower), "%s", cmd ? cmd : "");
    for (tok = strtok_r(lower, " \t", &save); tok;
	 tok = strtok_r(NULL, " \t", &save)) {
	if (!strncmp(tok, flag, fl) &&
	    (tok[fl] == '\0' || tok[fl] == '=' || flag[fl - 1] == '='))
	    return 1;
    }
    return 0;
}

int
ash_capture_classify(const char *cmd)
{
    static const char *const always_live[] = {
	"watch", "top", "htop", "iotop", "atop", "glances", "iftop",
	"nload", "multitail", "yes", "tcpdump", "vmstat", "iostat",
	"sar", NULL
    };
    static const char *const interactive[] = {
	"vim", "vi", "nvim", "nano", "micro", "hx", "helix", "kak",
	"emacs", "emacsclient", "man", "more", "less", "ssh", "telnet",
	"tmux", "screen", "script", "python", "python3", "node", "irb",
	"ruby", "php", "lua", "sqlite3", "mysql", "psql", "ftp", "sftp",
	"gdb", "lldb", "bc", "fzf", "ranger", "lazygit", "mutt",
	"neomutt", "irssi", "weechat", "cmus", "ncmpcpp", "links", "w3m",
	NULL
    };
    static const char *const follow_progs[] = {
	"tail", "journalctl", "dmesg", "less", "ping", "inotifywait", NULL
    };
    /* The same live substrings ash_transcript.c uses for its 1 KB cap, so
     * a streaming command is never redirected into an unbounded buffer. */
    static const char *const live_substrings[] = {
	"tail -f", "tailf ", "journalctl -f", "journalctl --follow",
	"dmesg -w", "dmesg --follow", "docker logs -f", "kubectl logs -f",
	"less +F", NULL
    };
    char prog[128];
    int i;

    if (cmd) {
	for (i = 0; live_substrings[i]; i++)
	    if (strstr(cmd, live_substrings[i]))
		return ASH_CAP_LIVE;
    }
    first_program(cmd, prog, sizeof(prog));
    if (!prog[0])
	return ASH_CAP_PLAIN;
    if (has_flag(cmd, "+f") && !strcmp(prog, "less"))
	return ASH_CAP_LIVE;
    if (str_in(prog, always_live))
	return ASH_CAP_LIVE;
    if (str_in(prog, interactive))
	return ASH_CAP_INTERACTIVE;
    if (str_in(prog, follow_progs)) {
	if (!strcmp(prog, "ping")) {
	    /* ping without a count runs forever: live. */
	    if (!has_flag(cmd, "-c") && !has_flag(cmd, "--count"))
		return ASH_CAP_LIVE;
	    return ASH_CAP_PLAIN;
	}
	if (has_flag(cmd, "-f") || has_flag(cmd, "-F") ||
	    has_flag(cmd, "--follow") || has_flag(cmd, "-w") ||
	    has_flag(cmd, "-W") || has_flag(cmd, "+F") ||
	    has_flag(cmd, "-m") || has_flag(cmd, "--follow="))
	    return ASH_CAP_LIVE;
    }
    return ASH_CAP_PLAIN;
}

char *
ash_capture_bound(const char *raw, int *truncated)
{
    static const char mark[] = "\n" ASH_TRUNC_MARK;
    size_t n, keep;
    char *out;

    if (!raw)
	raw = "";
    if (truncated)
	*truncated = 0;
    n = strlen(raw);
    if (n <= ASH_CMD_OUTPUT_CAP)
	return ash_strdup(raw);
    if (truncated)
	*truncated = 1;
    keep = ASH_CMD_OUTPUT_CAP > strlen(mark)
	 ? ASH_CMD_OUTPUT_CAP - strlen(mark) : 0;
    out = (char *) malloc(ASH_CMD_OUTPUT_CAP + 1);
    if (!out)
	return ash_strdup("");
    memcpy(out, raw, keep);
    memcpy(out + keep, mark, strlen(mark) + 1);
    return out;
}

static void
cap_close_fds(void)
{
    if (cap_out_fd >= 0) { close(cap_out_fd); cap_out_fd = -1; }
    if (cap_err_fd >= 0) { close(cap_err_fd); cap_err_fd = -1; }
    if (cap_saved_out >= 0) { close(cap_saved_out); cap_saved_out = -1; }
    if (cap_saved_err >= 0) { close(cap_saved_err); cap_saved_err = -1; }
}

int
ash_capture_begin(const char *cmd)
{
    int mode = ash_capture_classify(cmd);

    /* Every begin owes exactly one end. A nested begin (an agent proposal
     * running while the owner's command is already captured) must leave the
     * outer saved fds and depth alone: only the outermost pair touches fd 1/2. */
    if (cap_engaged) {
	cap_depth++;
	return mode;
    }
    cap_engaged = 1;               /* the outermost end hook is now owed */
    cap_depth = 1;
    cap_mode = mode;
    if (mode != ASH_CAP_PLAIN)
	return cap_mode;              /* opaque: no redirection at all */

    cap_out_fd = cap_memfd();
    cap_err_fd = cap_memfd();
    if (cap_out_fd < 0 || cap_err_fd < 0) {
	cap_close_fds();
	cap_mode = ASH_CAP_PLAIN;
	return ASH_CAP_PLAIN;
    }
    cap_saved_out = dup(1);
    cap_saved_err = dup(2);
    if (cap_saved_out < 0 || cap_saved_err < 0 ||
	dup2(cap_out_fd, 1) < 0 || dup2(cap_err_fd, 2) < 0) {
	if (cap_saved_out >= 0) dup2(cap_saved_out, 1);
	if (cap_saved_err >= 0) dup2(cap_saved_err, 2);
	cap_close_fds();
	cap_mode = ASH_CAP_PLAIN;
	return ASH_CAP_PLAIN;
    }
    cap_active = 1;
    return ASH_CAP_PLAIN;
}

/* Read a bounded amount of raw bytes from an anonymous capture fd into a
 * malloc'd, NUL-terminated buffer. Shared with the in-process executor so
 * no capture layer ever goes through the filesystem. */
char *
ash_capture_read(int fd, size_t *len)
{
    struct stat st;
    size_t cap, off = 0;
    char *buf;

    *len = 0;
    if (fd < 0 || lseek(fd, 0, SEEK_SET) < 0)
	return ash_strdup("");
    cap = (size_t) ASH_CMD_OUTPUT_CAP * 4;
    if (fstat(fd, &st) == 0 && st.st_size > 0 && (size_t) st.st_size < cap)
	cap = (size_t) st.st_size;
    buf = (char *) malloc(cap + 1);
    if (!buf)
	return ash_strdup("");
    while (off < cap) {
	ssize_t n = read(fd, buf + off, cap - off);
	if (n <= 0)
	    break;
	off += (size_t) n;
    }
    buf[off] = '\0';
    *len = off;
    return buf;
}

/* Unbounded read of an anonymous capture fd, used only for the verbatim
 * replay to the owner. ash_capture_read() keeps its 4x cap for callers
 * that need a bounded memory buffer; replay must never cut normal stdout
 * mid-line at 32768 bytes. Grows on EOF pressure so even a memfd whose
 * size is not yet visible is drained completely. */
static char *
cap_slurp_all(int fd, size_t *len)
{
    struct stat st;
    size_t cap = 4096, off = 0;
    char *buf, *nb;

    *len = 0;
    if (fd < 0 || lseek(fd, 0, SEEK_SET) < 0)
	return ash_strdup("");
    if (fstat(fd, &st) == 0 && st.st_size > 0 &&
	(size_t) st.st_size < (size_t) -1 - 1)
	cap = (size_t) st.st_size + 1;
    buf = (char *) malloc(cap);
    if (!buf)
	return ash_strdup("");
    for (;;) {
	ssize_t n = read(fd, buf + off, cap - off);
	if (n < 0) {
	    if (errno == EINTR)
		continue;
	    break;
	}
	if (n == 0)
	    break;
	off += (size_t) n;
	if (off == cap) {
	    if (cap > (size_t) -1 / 2)
		break;
	    nb = (char *) realloc(buf, cap * 2);
	    if (!nb)
		break;
	    buf = nb;
	    cap *= 2;
	}
    }
    buf[off] = '\0';
    *len = off;
    return buf;
}

static void
cap_replay(int fd, const char *data, size_t len)
{
    size_t off = 0;
    while (off < len) {
	ssize_t w = write(fd, data + off, len - off);
	if (w <= 0)
	    break;
	off += (size_t) w;
    }
}

/* True when fd still refers to one of our capture files. If the owner's
 * command redirected fd 1/2 itself (`exec >/dev/tty`), the fd no longer
 * matches and the end hook must leave that new destination alone. */
static int
fd_is_capture(int fd)
{
    struct stat a, b;
    if (fstat(fd, &a) < 0)
	return 0;
    if (cap_out_fd >= 0 && fstat(cap_out_fd, &b) == 0 &&
	a.st_dev == b.st_dev && a.st_ino == b.st_ino)
	return 1;
    if (cap_err_fd >= 0 && fstat(cap_err_fd, &b) == 0 &&
	a.st_dev == b.st_dev && a.st_ino == b.st_ino)
	return 1;
    return 0;
}

/* Collect the raw bytes from the memfds, put fd 1/2 back on the owner's
 * fds and replay the bytes there. Shared by the normal end hook and the
 * pre-exec release so both paths restore the terminal exactly once. */
static void
cap_restore(char **so, char **se, size_t *nl, size_t *el)
{
    int keep_out = !fd_is_capture(1), keep_err = !fd_is_capture(2);

    /* Flush stdio while fd 1/2 still point at the memfds, so buffered
     * builtin output lands in them before we restore the owner's fds. */
    fflush(NULL);
    *so = cap_slurp_all(cap_out_fd, nl);
    *se = cap_slurp_all(cap_err_fd, el);
    if (!keep_out && cap_saved_out >= 0 && dup2(cap_saved_out, 1) < 0) {
	int tty = open("/dev/tty", O_WRONLY);
	if (tty >= 0) { dup2(tty, 1); close(tty); }
    }
    if (!keep_err && cap_saved_err >= 0 && dup2(cap_saved_err, 2) < 0) {
	int tty = open("/dev/tty", O_WRONLY);
	if (tty >= 0) { dup2(tty, 2); close(tty); }
    }
    cap_close_fds();
    /* Replay the RAW bytes to the owner, verbatim, on the right fds. */
    cap_replay(1, *so, *nl);
    cap_replay(2, *se, *el);
    cap_active = 0;
}

/* zsh is about to replace this process with an external command (the `exec`
 * builtin, or a last-command exec). No end hook will run in the new process,
 * so disarm the capture NOW: the new shell must inherit fd 1/2 on the
 * owner's terminal, not on an orphaned capture fd. */
void
ash_capture_release(void)
{
    char *so, *se;
    size_t nl, el;

    if (!cap_engaged && !cap_active)
	return;
    if (cap_active) {
	cap_restore(&so, &se, &nl, &el);
	free(so);
	free(se);
    }
    cap_engaged = 0;
    cap_depth = 0;
    cap_mode = ASH_CAP_PLAIN;
}

const char *
ash_capture_marker(int mode)
{
    if (mode == ASH_CAP_LIVE)
	return ASH_LIVE_MARK;
    if (mode == ASH_CAP_INTERACTIVE)
	return ASH_INTERACTIVE_MARK;
    return NULL;
}

/* The owner's terminal fd saved at the outermost capture begin. The pty
 * relay for screen programs uses it to hand bytes back before returning
 * them to the agent loop in memory. */
int
ash_capture_owner_out(void)
{
    return cap_saved_out >= 0 ? cap_saved_out : -1;
}

int
ash_capture_end(char *out, size_t cap)
{
    int mode = cap_mode;
    char *stdout_raw, *stderr_raw, *combined, *bounded;
    size_t nl = 0, el = 0;

    if (out && cap)
	out[0] = '\0';
    if (cap_depth > 1) {
	/* A nested begin/end pair. The outer capture stays installed and its
	 * saved fds stay intact; only the outermost end restores fd 1/2. */
	cap_depth--;
	return mode;
    }
    cap_depth = 0;
    cap_engaged = 0;               /* the outermost end hook is honoured */
    if (!cap_active) {
	if (mode == ASH_CAP_LIVE)
	    snprintf(out ? out : (char[1]){0}, out ? cap : 1, "%s",
		     ASH_LIVE_MARK);
	else if (mode == ASH_CAP_INTERACTIVE)
	    snprintf(out ? out : (char[1]){0}, out ? cap : 1, "%s",
		     ASH_INTERACTIVE_MARK);
	return mode;
    }
    cap_restore(&stdout_raw, &stderr_raw, &nl, &el);

    combined = (char *) malloc(nl + el + 2);
    if (combined) {
	memcpy(combined, stdout_raw, nl);
	memcpy(combined + nl, stderr_raw, el);
	combined[nl + el] = '\0';
	bounded = ash_capture_bound(combined, NULL);
	if (bounded) {
	    snprintf(out ? out : (char[1]){0}, out ? cap : 1, "%s", bounded);
	    free(bounded);
	}
	free(combined);
    }
    free(stdout_raw); free(stderr_raw);
    return mode;
}
