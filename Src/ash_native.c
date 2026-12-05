/*
 * ash_native.c - zsh glue for the pure-C ash agentic loop.
 *
 * This is the ONLY file that includes zsh headers. Everything else in Src/ash_*.c
 * is self-contained C. There is no Python and no opencode CLI wrapper at
 * runtime: the command hooks write real-text JSONL directly through
 * ash_transcript.c; ash-ask runs the bounded loop in-process through
 * ash_agent.c; ash-route runs the embedded router in-process through
 * ash_router.c and records the decision through ash_transcript.c.
 *
 * The opt-in gate for the native command hooks is unchanged: a plain zsh,
 * including zsh's own Test shells, forks nothing and writes nothing. The
 * ash-ask builtin independently requires ASH_AGENT_ENABLED.
 */
#include "zsh.mdh"
#include "ash_port.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define ASH_MAX_TEXT 4096
#define ASH_MAX_QUERY 2000

static char *ash_session;
static char *ash_last_cmd;
static char *ash_started_ms;
static int  ash_pending;
static int  ash_cmd_mode = ASH_CAP_PLAIN;

static char *
ash_zenv(const char *name)
{
    char *v = zgetenv((char *) name);
    int len = 0;
    if (!v)
	return NULL;
    v = unmetafy(ztrdup(v), &len);
    return v;
}

static int
ash_env_is_on(const char *name)
{
    char *v = ash_zenv(name);
    int on = 0;
    if (v && (!strcmp(v, "1") || !strcasecmp(v, "true") ||
	      !strcasecmp(v, "yes")))
	on = 1;
    if (v)
	zsfree(v);
    return on;
}

static int
ash_env_set(const char *name)
{
    char *v = ash_zenv(name);
    int set = v && *v;
    if (v)
	zsfree(v);
    return set;
}

static int
ash_opted_in(void)
{
    return ash_env_is_on("ASH_AGENT_ENABLED") ||
	   ash_env_set("ASH_SESSION") ||
	   ash_env_set("ASH_TRANSCRIPT_DIR") ||
	   ash_env_set("ASH_SESSIONS_DIR");
}

static long long
ash_znow_ms(void)
{
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return ((long long) tv.tv_sec * 1000) + (tv.tv_usec / 1000);
}

/* ------------------------------------------------------------------ *
 * Execution of an agent proposal, with no filesystem capture at all.
 *
 * Plain commands: parse_string() takes the exact bytes verbatim (heredocs
 * and continuations survive), execode() runs in THIS zsh process so cwd,
 * exports, aliases and functions persist, and two anonymous memfds receive
 * fd 1/2. The bytes are read straight back into a bounded memory buffer.
 *
 * Live/full-screen programs: a foreground child on its own pty. The shell
 * owns the master, relays every byte to the owner's real terminal AND into
 * a bounded in-memory buffer for the agent loop. No /tmp file, no screen
 * bytes in a disk transcript, and nvim/top keep a real tty.
 * ------------------------------------------------------------------ */

#ifndef MFD_CLOEXEC
#define MFD_CLOEXEC 0x0001U
#endif

static int
ash_exec_memfd(void)
{
#ifdef SYS_memfd_create
    return (int) syscall(SYS_memfd_create, "ash-agent", MFD_CLOEXEC);
#else
    return -1;
#endif
}

/* Relay one chunk to the owner's terminal and into the bounded buffer. */
static void
ash_relay_chunk(char *out, size_t cap, size_t *len,
		int ttyfd, const char *buf, size_t n)
{
    size_t off = 0, keep = n, room;

    room = (out && cap > *len + 1) ? cap - *len - 1 : 0;
    if (keep > room)
	keep = room;
    if (keep) {
	memcpy(out + *len, buf, keep);
	*len += keep;
	out[*len] = '\0';
    }
    while (ttyfd >= 0 && off < n) {
	ssize_t w = write(ttyfd, buf + off, n - off);
	if (w <= 0)
	    break;
	off += (size_t) w;
    }
}

static int
ash_pty_relay(const char *cmd, char *out, size_t cap, int timeout_s)
{
    int master, slave, ttyfd, tty_owned = 0, status = 0, reaped = 0;
    pid_t pid;
    char buf[4096];
    size_t len = 0;
    time_t deadline = time(NULL) + (timeout_s > 0 ? timeout_s : 20);

    master = posix_openpt(O_RDWR | O_NOCTTY);
    if (master < 0)
	return -1;
    if (grantpt(master) < 0 || unlockpt(master) < 0) {
	close(master);
	return -1;
    }
    slave = open(ptsname(master), O_RDWR | O_NOCTTY);
    if (slave < 0) { close(master); return -1; }
    pid = fork();
    if (pid < 0) { close(slave); close(master); return -1; }
    if (pid == 0) {
	setsid();
	ioctl(slave, TIOCSCTTY, 0);
	dup2(slave, 0);
	dup2(slave, 1);
	dup2(slave, 2);
	close(master);
	if (slave > 2)
	    close(slave);
	execlp("sh", "sh", "-c", cmd, (char *) NULL);
	_exit(127);
    }
    close(slave);
    ttyfd = ash_capture_owner_out();
    if (ttyfd < 0) { ttyfd = open("/dev/tty", O_WRONLY); tty_owned = 1; }
    if (ttyfd < 0) { ttyfd = 1; tty_owned = 0; }

    for (;;) {
	struct pollfd pfd;
	ssize_t r;
	pfd.fd = master;
	pfd.events = POLLIN;
	pfd.revents = 0;
	if (poll(&pfd, 1, 100) > 0) {
	    r = read(master, buf, sizeof(buf));
	    if (r > 0) {
		ash_relay_chunk(out, cap, &len, ttyfd, buf, (size_t) r);
		continue;
	    }
	    if (r == 0 || (r < 0 && errno != EINTR))
		break;
	}
	if (waitpid(pid, &status, WNOHANG) == pid) {
	    reaped = 1;
	    /* Drain whatever the child wrote before it exited. */
	    for (;;) {
		r = read(master, buf, sizeof(buf));
		if (r <= 0)
		    break;
		ash_relay_chunk(out, cap, &len, ttyfd, buf, (size_t) r);
	    }
	    break;
	}
	if (time(NULL) >= deadline) {
	    kill(pid, SIGKILL);
	    waitpid(pid, &status, 0);
	    reaped = 1;
	    break;
	}
    }
    if (!reaped)
	waitpid(pid, &status, 0);
    close(master);
    if (tty_owned && ttyfd >= 0)
	close(ttyfd);
    return WIFEXITED(status) ? WEXITSTATUS(status) : -1;
}

static int
ash_zsh_exec(const char *cmd, char *out, size_t cap, int timeout_s)
{
    Eprog prog;
    int ofd = -1, efd = -1, saved_out = -1, saved_err = -1;
    int mode, rc = -1, captured = 0;
    char *so, *se, *both, *bounded;
    size_t n1 = 0, n2 = 0;

    if (out && cap)
	out[0] = '\0';
    if (!cmd || !*cmd)
	return -1;

    mode = ash_capture_classify(cmd);
    if (mode != ASH_CAP_PLAIN)
	return ash_pty_relay(cmd, out, cap, timeout_s);

    /* parse_string() takes the raw bytes verbatim, so heredocs and every
     * continuation line survive exactly as the model proposed them. */
    pushheap();
    prog = parse_string((char *) cmd, 0);
    if (!prog) {
	popheap();
	if (out && cap)
	    snprintf(out, cap, "ash: could not parse proposed command");
	return 1;
    }

    ofd = ash_exec_memfd();
    efd = ash_exec_memfd();
    if (ofd >= 0 && efd >= 0) {
	fflush(NULL);
	saved_out = dup(1);
	saved_err = dup(2);
	if (saved_out >= 0 && saved_err >= 0 &&
	    dup2(ofd, 1) >= 0 && dup2(efd, 2) >= 0) {
	    captured = 1;
	    execode(prog, 1, 0, "ash-agent");
	    rc = lastval;
	    fflush(NULL);
	    if (dup2(saved_out, 1) < 0) {
		int tty = open("/dev/tty", O_WRONLY);
		if (tty >= 0) { dup2(tty, 1); close(tty); }
	    }
	    if (dup2(saved_err, 2) < 0) {
		int tty = open("/dev/tty", O_WRONLY);
		if (tty >= 0) { dup2(tty, 2); close(tty); }
	    }
	} else if (saved_out >= 0 && dup2(saved_out, 1) < 0) {
	    int tty = open("/dev/tty", O_WRONLY);
	    if (tty >= 0) { dup2(tty, 1); close(tty); }
	}
    }
    if (!captured) {
	/* No memfd could be set up: still run in-process, never fork. */
	execode(prog, 1, 0, "ash-agent");
	rc = lastval;
    }
    /* errexit must not abort the outer builtin because a proposal failed. */
    errflag &= ~ERRFLAG_ERROR;
    popheap();
    if (saved_out >= 0) close(saved_out);
    if (saved_err >= 0) close(saved_err);

    if (captured && out && cap) {
	so = ash_capture_read(ofd, &n1);
	se = ash_capture_read(efd, &n2);
	both = (char *) malloc(n1 + n2 + 1);
	if (both) {
	    if (n1)
		memcpy(both, so, n1);
	    if (n2)
		memcpy(both + n1, se, n2);
	    both[n1 + n2] = '\0';
	    bounded = ash_capture_bound(both, NULL);
	    if (bounded) {
		snprintf(out, cap, "%s", bounded);
		free(bounded);
	    }
	    free(both);
	}
	free(so);
	free(se);
    }
    if (ofd >= 0) close(ofd);
    if (efd >= 0) close(efd);
    return rc;
}

/**/
mod_export void
ash_native_init(void)
{
    char *s, *shared;
    char buf[256];

    /* Every proposed command runs in this zsh process. Set before any builtin
     * can call ash_run_command(). */
    ash_set_exec_hook(ash_zsh_exec);

    s = ash_zenv("ASH_SESSION");
    shared = ash_zenv("ASH_SESSION_SHARED");

    if (s && *s) {
	if (shared && (!strcmp(shared, "1") ||
		       !strcasecmp(shared, "true") ||
		       !strcasecmp(shared, "yes"))) {
	    ash_session = ztrdup(s);
	} else {
	    snprintf(buf, sizeof(buf), "%s-%d", s, (int) getpid());
	    ash_session = ztrdup(buf);
	}
    } else {
	time_t now = time(NULL);
	struct tm *tm = localtime(&now);
	if (tm)
	    strftime(buf, sizeof(buf), "ash-%Y%m%d", tm);
	else
	    snprintf(buf, sizeof(buf), "ash-00000000");
	snprintf(buf + strlen(buf), sizeof(buf) - strlen(buf), "-%d",
		 (int) getpid());
	ash_session = ztrdup(buf);
    }
    if (s)
	zsfree(s);
    if (shared)
	zsfree(shared);
    /* Pure-C transcript uses exactly this per-pid session name. */
    ash_transcript_init();
    ash_transcript_set_session(ash_session);
    setsparam("ASH_SESSION", ztrdup(ash_session));
}

/**/
mod_export int
bin_ash_session(char *name, char **argv, UNUSED(Options ops), UNUSED(int func))
{
    if (argv && argv[0]) {
	zwarnnam(name, "usage: ash-session");
	return 1;
    }
    if (!ash_session) {
	zwarnnam(name, "ash session not initialised");
	return 1;
    }
    fprintf(stdout, "%s\n", ash_session);
    fflush(stdout);
    return 0;
}

/**/
mod_export void
ash_native_cmd_start(char *cmd, int capture)
{
    char *txt;
    int len;
    char buf[32];

    if (!ash_session || !ash_opted_in() ||
	ash_env_is_on("ASH_NATIVE_DISABLED"))
	return;
    txt = unmetafy(ztrdup(cmd ? cmd : ""), &len);
    if (len > ASH_MAX_TEXT)
	txt[ASH_MAX_TEXT] = '\0';
    if (ash_last_cmd)
	zsfree(ash_last_cmd);
    ash_last_cmd = ztrdup(txt);
    if (ash_started_ms)
	zsfree(ash_started_ms);
    snprintf(buf, sizeof(buf), "%lld", ash_znow_ms());
    ash_started_ms = ztrdup(buf);
    ash_pending = 1;
    ash_transcript_cmd("command_start", txt, 0, 0, 0);
    /* Only bounded plain commands are captured. Live/streaming and
     * full-screen programs keep the owner's real tty: no memfd, no fd
     * redirection, no screen bytes in a transcript.
     *
     * `capture` is 1 for the interactive/script loop, which owns one
     * start/end pair per top-level command. execstring() (`zsh -c` / -fc)
     * has only one pair for the WHOLE program: that program can be a loop
     * running hundreds of builtins. Engaging capture there would park
     * every byte in one memfd until the end and replay only a bounded
     * prefix, truncating normal stdout. Non-interactive top-level leaves
     * fd 1/2 on the owner and still logs the transcript pair. */
    ash_cmd_mode = ASH_CAP_PLAIN;
    if (capture) {
	ash_cmd_mode = ash_capture_classify(txt);
	if (ash_cmd_mode == ASH_CAP_PLAIN)
	    (void) ash_capture_begin(txt);
    }
    zsfree(txt);
}

/**/
mod_export void
ash_native_cmd_end(int status)
{
    long long started = 0;
    char out[ASH_CMD_OUTPUT_BUF];
    if (!ash_session || !ash_pending || !ash_opted_in())
	return;
    ash_pending = 0;
    if (ash_started_ms)
	started = strtoll(ash_started_ms, NULL, 10);
    out[0] = '\0';
    if (ash_cmd_mode != ASH_CAP_PLAIN) {
	/* No capture was engaged for a screen program: fd 1/2 stayed on the
	 * owner's tty the whole time. Only the short opaque marker is logged. */
	const char *mark = ash_capture_marker(ash_cmd_mode);
	if (mark)
	    snprintf(out, sizeof(out), "%s", mark);
	ash_cmd_mode = ASH_CAP_PLAIN;
	ash_transcript_cmd_output("command_end",
				  ash_last_cmd ? ash_last_cmd : "",
				  1, status, started, out);
	return;
    }
    /* Restores fd 1/2 from the memfds, replays the RAW bytes to the owner,
     * and returns the bounded captured text for the transcript. */
    (void) ash_capture_end(out, sizeof(out));
    ash_cmd_mode = ASH_CAP_PLAIN;
    if (out[0])
	ash_transcript_cmd_output("command_end",
				  ash_last_cmd ? ash_last_cmd : "",
				  1, status, started, out);
    else
	ash_transcript_cmd("command_end",
			   ash_last_cmd ? ash_last_cmd : "",
			   1, status, started);
}

/* ---- streaming pane writer -------------------------------------------
 * The C loop hands each finished display block here as soon as it exists.
 * Write it to stdout and flush at once, so the owner sees a command before
 * the next provider call. Styling matches ash-show-output exactly: label
 * lines are dimmed only when NO_COLOR is unset; command output and user
 * text are never touched. No jobs, no ids, no notifications, no buffering
 * until the end of the turn. */
typedef struct {
    int blocks;
} ash_stream_state_t;

static int
ash_stream_label(const char *line, size_t n)
{
    static const char *const labels[] = {
	"ash: executed ", "exit: ", "ash: denied: ", "ash: no reply",
	"> ", "[ash done] "
    };
    size_t i;
    for (i = 0; i < sizeof(labels) / sizeof(labels[0]); i++) {
	size_t l = strlen(labels[i]);
	if (n >= l && !strncmp(line, labels[i], l))
	    return 1;
    }
    return 0;
}

static void
ash_stream_emit(const char *block, void *ctx)
{
    ash_stream_state_t *st = (ash_stream_state_t *) ctx;
    const char *p = block ? block : "";
    char *nc;
    int no_color;

    if (!*p)
	return;
    nc = ash_zenv("NO_COLOR");
    no_color = nc && *nc;
    if (nc)
	zsfree(nc);
    if (st && st->blocks == 0) {
	/* First streamed block. Stop the initial spinner and erase its line
	 * before the output, so "working on it" is not repeated per turn. */
	char *bp = ash_zenv("ASH_BUSY_PID");
	if (bp && *bp) {
	    pid_t spinner = (pid_t) atoi(bp);
	    if (spinner > 0) {
		kill(spinner, SIGTERM);
		fputs("\r\033[K", stdout);
		fflush(stdout);
	    }
	    zsfree(bp);
	}
    }
    if (st)
	st->blocks++;
    while (*p) {
	const char *e = strchr(p, '\n');
	size_t n = e ? (size_t) (e - p) : strlen(p);
	int dim = !no_color && ash_stream_label(p, n);
	if (dim)
	    fputs("\033[2m", stdout);
	fwrite(p, 1, n, stdout);
	if (dim)
	    fputs("\033[22m", stdout);
	fputc('\n', stdout);
	if (!e)
	    break;
	p = e + 1;
    }
    fflush(stdout);
}

/* Join builtin argv into one malloc'd (zsh-owned) string. */
static char *
ash_join_argv(char **argv)
{
    char *out;
    size_t cap = ASH_MAX_QUERY + 1, len = 0;
    int i;
    out = zalloc(cap);
    out[0] = '\0';
    for (i = 0; argv && argv[i]; i++) {
	char *orig = unmetafy(ztrdup(argv[i]), NULL);
	size_t l = strlen(orig);
	if (len + l + 2 >= cap)
	    break;
	if (i)
	    out[len++] = ' ';
	memcpy(out + len, orig, l);
	len += l;
	out[len] = '\0';
	zsfree(orig);
    }
    out[len] = '\0';
    return out;
}

/* Router-first Enter path: one in-process decision + sink record. */
/**/
mod_export int
bin_ash_route(char *name, char **argv, UNUSED(Options ops), UNUSED(int func))
{
    char *text;
    char *decision;
    char *label, *conf;
    double confv = 0.0;
    int agent;

    if (!argv || !argv[0]) {
	zwarnnam(name, "usage: ash-route <line>");
	return 1;
    }
    text = ash_join_argv(argv);
    decision = ash_honest_route(text);
    if (!decision) {
	zsfree(text);
	return 3;
    }
    label = ash_json_get(decision, "label");
    conf = ash_json_get(decision, "confidence");
    if (conf)
	confv = atof(conf);
    agent = (label && !strcmp(label, "query") && confv >= 0.5) ? 1 : 0;

    ash_transcript_router(text, decision);
    fprintf(stdout, "DECISION\t%s\n", decision);
    fprintf(stdout, "LABEL\t%s\n", label ? label : "");
    fprintf(stdout, "CONF\t%s\n", conf ? conf : "0");
    fprintf(stdout, "AGENT\t%d\n", agent);
    fflush(stdout);
    free(decision); free(label); free(conf);
    zsfree(text);
    return 0;
}

/**/
mod_export int
bin_ash_ask(char *name, char **argv, UNUSED(Options ops), UNUSED(int func))
{
    char *query;
    char *decision;
    char *force;
    ash_turn_result_t result;
    ash_stream_state_t stream = { 0 };

    /* Opt-in gate first: no agent turn, no provider call, no agent event. */
    if (!ash_env_is_on("ASH_AGENT_ENABLED")) {
	zwarnnam(name, "ash agent path is disabled; set ASH_AGENT_ENABLED=1");
	return 2;
    }
    decision = ash_zenv("ASH_ROUTER_DECISION");
    force = ash_zenv("ASH_ROUTE_FORCE");
    query = ash_join_argv(argv);
    if (!*query) {
	zwarnnam(name, "usage: ash-ask <query>");
	zsfree(query);
	if (decision) zsfree(decision);
	if (force) zsfree(force);
	return 1;
    }

    setsparam("ASH_REPLY", ztrdup(""));
    setsparam("ASH_STREAMED", ztrdup(""));
    setsparam("ASH_EXEC_STATUS", ztrdup(""));
    setsparam("ASH_EXEC_EXIT", ztrdup(""));
    setsparam("ASH_EXEC_COMMAND", ztrdup(""));
    setsparam("ASH_EXEC_OUTPUT", ztrdup(""));
    setsparam("ASH_EXEC_REASON", ztrdup(""));

    ash_agent_turn_stream(query, (decision && *decision) ? decision : NULL,
			  &result, ash_stream_emit, &stream);
    setsparam("ASH_STREAMED", ztrdup(stream.blocks ? "1" : ""));

    setsparam("ASH_REPLY", ztrdup(result.reply));
    setsparam("ASH_EXEC_STATUS", ztrdup(result.exec_status));
    setsparam("ASH_EXEC_EXIT", ztrdup(result.exec_exit));
    setsparam("ASH_EXEC_COMMAND", ztrdup(result.exec_command));
    setsparam("ASH_EXEC_OUTPUT", ztrdup(result.exec_output));
    setsparam("ASH_EXEC_REASON", ztrdup(result.exec_reason));

    zsfree(query);
    if (decision) zsfree(decision);
    if (force) zsfree(force);
    return result.rc;
}
