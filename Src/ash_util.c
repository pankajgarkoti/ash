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

/* Bounded /bin/sh -c runner. Blocks SIGCHLD while waiting so zsh's job
 * reaper cannot consume the child's status before we do. */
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
    if (!cmd || !*cmd || pipe(fds) < 0)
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
