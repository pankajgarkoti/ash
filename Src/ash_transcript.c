/* ash_transcript.c - redacted JSONL transcripts, pure C.
 *
 * Two stores, matching the Python source of truth:
 *   sink:    ASH_TRANSCRIPT_DIR/<session>.jsonl   (command_* + router_decision)
 *   agent:   ASH_SESSIONS_DIR/<session>/transcript.jsonl (agent_* events)
 * agent_query/agent_done are written to both (append_audit). Everything is
 * redacted by the caller before it is passed here. Sessions are per-pid
 * unless ASH_SESSION_SHARED opts in.
 *
 * Third-parity fix (owner 2 Dec): the DIRECTORIES are resolved lazily, at
 * call time, not snapshotted at ash_native_init(). The Python bridge read
 * ASH_TRANSCRIPT_DIR / ASH_SESSIONS_DIR from the environment at call time, so
 * exports from ~/.zshrc (sourced AFTER init) took effect. Resolving on each
 * write/path lookup restores that. The per-pid SESSION id stays fixed at
 * init, as required, and ash_transcript_set_session() still pins it.
 */
#include "ash_port.h"

#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

static char  ash_session[256];
static int   ash_ready = 0;

const char *
ash_transcript_session(void)
{
    if (!ash_ready)
	ash_transcript_init();
    return ash_session;
}

/* Resolve the sink/agent directories from the CURRENT environment. Called on
 * every write and path lookup, so .zshrc exports are honoured. */
static void
resolve_dirs(char *sink, size_t scap, char *agent, size_t acap)
{
    char *v, *home;
    v = ash_env("ASH_TRANSCRIPT_DIR");
    if (v && *v) {
	snprintf(sink, scap, "%s", v);
    } else {
	home = ash_env("HOME");
	snprintf(sink, scap, "%s/.local/state/ash/sessions",
		 home ? home : "/root");
	free(home);
    }
    free(v);
    v = ash_env("ASH_SESSIONS_DIR");
    if (v && *v)
	snprintf(agent, acap, "%s", v);
    else
	snprintf(agent, acap, "%s", sink);
    free(v);
}

void
ash_transcript_init(void)
{
    char *sess, *shared;
    char buf[256];
    time_t now;
    struct tm *tm;

    /* Idempotent: only the SESSION id is fixed here, once. Directories are
     * deliberately NOT captured (see resolve_dirs above). */
    if (ash_ready)
	return;
    memset(ash_session, 0, sizeof(ash_session));
    sess = ash_env("ASH_SESSION");
    shared = ash_env("ASH_SESSION_SHARED");
    if (sess && *sess) {
	if (shared && (!strcmp(shared, "1") ||
		       !strcasecmp(shared, "true") ||
		       !strcasecmp(shared, "yes"))) {
	    snprintf(ash_session, sizeof(ash_session), "%s", sess);
	} else {
	    snprintf(ash_session, sizeof(ash_session), "%.200s-%d", sess,
		     (int) getpid());
	}
    } else {
	now = time(NULL);
	tm = localtime(&now);
	if (tm)
	    strftime(buf, sizeof(buf), "ash-%Y%m%d", tm);
	else
	    snprintf(buf, sizeof(buf), "ash-00000000");
	snprintf(ash_session, sizeof(ash_session), "%.200s-%d", buf,
		 (int) getpid());
    }
    free(sess); free(shared);
    ash_ready = 1;
}

/* Let the zsh glue (ash_native.c) force the exact per-pid session name. */
void
ash_transcript_set_session(const char *s)
{
    if (!ash_ready)
	ash_transcript_init();
    if (s && *s)
	snprintf(ash_session, sizeof(ash_session), "%s", s);
}

static void
ensure_dir(const char *path)
{
    char tmp[512];
    char *p;
    snprintf(tmp, sizeof(tmp), "%s", path);
    for (p = tmp + 1; *p; p++) {
	if (*p == '/') {
	    char save = *p;
	    *p = '\0';
	    mkdir(tmp, 0700);
	    *p = save;
	}
    }
    mkdir(tmp, 0700);
}

static int
append_line(const char *path, const char *line)
{
    int fd;
    size_t n = strlen(line);
    fd = open(path, O_WRONLY | O_CREAT | O_APPEND, 0600);
    if (fd < 0)
	return -1;
    if (flock(fd, LOCK_EX) != 0) {
	close(fd);
	return -1;
    }
    if (write(fd, line, n) != (ssize_t) n ||
	write(fd, "\n", 1) != 1) {
	flock(fd, LOCK_UN);
	close(fd);
	return -1;
    }
    flock(fd, LOCK_UN);
    close(fd);
    return 0;
}

static void
sink_path(char *out, size_t cap, const char *sink)
{
    snprintf(out, cap, "%s/%s.jsonl", sink, ash_session);
}

static void
agent_path(char *out, size_t cap, const char *agent)
{
    snprintf(out, cap, "%s/%s/transcript.jsonl", agent, ash_session);
}

const char *
ash_transcript_sink_path(void)
{
    static char path[1024];
    char sink[512], agent[512];
    if (!ash_ready)
	ash_transcript_init();
    resolve_dirs(sink, sizeof(sink), agent, sizeof(agent));
    sink_path(path, sizeof(path), sink);
    return path;
}

int
ash_transcript_write(const char *object_json, int to_sink, int to_agent)
{
    char sink[512], agent[512], dir[1024], path[1024];
    if (!ash_ready)
	ash_transcript_init();
    if (!object_json || !*object_json)
	return -1;
    resolve_dirs(sink, sizeof(sink), agent, sizeof(agent));
    if (to_sink) {
	sink_path(path, sizeof(path), sink);
	ensure_dir(sink);
	append_line(path, object_json);
    }
    if (to_agent) {
	snprintf(dir, sizeof(dir), "%s/%s", agent, ash_session);
	ensure_dir(dir);
	agent_path(path, sizeof(path), agent);
	append_line(path, object_json);
    }
    return 0;
}

static void
common_fields(char **buf, size_t *len, size_t *cap, const char *kind)
{
    char ts[64];
    char cwd[1024];
    char *cwdr, *esckind, *escsess, *esccwd;
    ash_now_iso(ts, sizeof(ts));
    if (getcwd(cwd, sizeof(cwd)) == NULL)
	snprintf(cwd, sizeof(cwd), ".");
    cwdr = ash_clean_and_redact(cwd);
    esckind = ash_json_escape(kind);
    escsess = ash_json_escape(ash_session);
    esccwd = ash_json_escape(cwdr ? cwdr : "");
    ash_buf_add(buf, len, cap,
		"{\"ts\":\"%s\",\"kind\":\"%s\",\"cwd\":\"%s\","
		"\"session\":\"%s\"", ts, esckind, esccwd, escsess);
    free(cwdr); free(esckind); free(escsess); free(esccwd);
}

int
ash_transcript_cmd(const char *kind, const char *text, int have_exit,
		   int exit_code, long long started_ms)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    char *red = ash_clean_and_redact(text ? text : "");
    char *esc = ash_json_escape(red ? red : "");
    common_fields(&buf, &len, &cap, kind);
    ash_buf_add(&buf, &len, &cap, ",\"text\":\"%s\"", esc);
    if (have_exit) {
	long long dur = ash_now_ms() - started_ms;
	if (dur < 0)
	    dur = 0;
	ash_buf_add(&buf, &len, &cap,
		    ",\"exit_code\":%d,\"duration_ms\":%lld",
		    exit_code, dur);
    }
    ash_buf_add(&buf, &len, &cap, "}");
    ash_transcript_write(buf, 1, 0);
    free(red); free(esc); free(buf);
    return 0;
}

/* Generous per-command output cap (8 KB).  Live/streaming commands are
 * capped at 1 KB so their endless output cannot overflow the transcript. */
#define ASH_SINK_OUTPUT_MAX 8192
#define ASH_LIVE_OUTPUT_MAX 1024

static int
live_command(const char *cmd)
{
    static const char *pats[] = {
	"tail -f", "tailf ", "watch ", "journalctl -f", "journalctl --follow",
	"dmesg -w", "dmesg --follow", "top ", "htop", "less +F", "docker logs -f",
	"kubectl logs -f", NULL
    };
    int i;
    if (!cmd)
	return 0;
    for (i = 0; pats[i]; i++)
	if (strstr(cmd, pats[i]))
	    return 1;
    return 0;
}

static char *
bounded_output(const char *raw, const char *cmd)
{
    size_t cap = live_command(cmd) ? ASH_LIVE_OUTPUT_MAX : ASH_SINK_OUTPUT_MAX;
    char *red = ash_clean_and_redact(raw ? raw : "");
    char *out;
    size_t n;
    if (!red)
	return ash_strdup("");
    n = strlen(red);
    if (n > cap) {
	red[cap] = '\0';
	out = (char *) malloc(strlen(red) + 80);
	snprintf(out, strlen(red) + 80,
		 "%s\n[ash: output capped at %zu bytes%s]", red, cap,
		 live_command(cmd) ? ", live command" : "");
	free(red);
	return out;
    }
    return red;
}

int
ash_transcript_cmd_output(const char *kind, const char *text, int have_exit,
			  int exit_code, long long started_ms,
			  const char *output)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    char *red = ash_clean_and_redact(text ? text : "");
    char *esc = ash_json_escape(red ? red : "");
    char *out = output ? bounded_output(output, text) : NULL;
    char *outesc = out ? ash_json_escape(out) : NULL;
    common_fields(&buf, &len, &cap, kind);
    ash_buf_add(&buf, &len, &cap, ",\"text\":\"%s\"", esc);
    if (have_exit) {
	long long dur = ash_now_ms() - started_ms;
	if (dur < 0)
	    dur = 0;
	ash_buf_add(&buf, &len, &cap,
		    ",\"exit_code\":%d,\"duration_ms\":%lld",
		    exit_code, dur);
    }
    if (outesc && *outesc)
	ash_buf_add(&buf, &len, &cap, ",\"output\":\"%s\"", outesc);
    ash_buf_add(&buf, &len, &cap, "}");
    ash_transcript_write(buf, 1, 0);
    free(red); free(esc); free(out); free(outesc); free(buf);
    return 0;
}

int
ash_transcript_router(const char *text, const char *decision_json)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    char *red = ash_clean_and_redact(text ? text : "");
    char *esc = ash_json_escape(red ? red : "");
    common_fields(&buf, &len, &cap, "router_decision");
    ash_buf_add(&buf, &len, &cap, ",\"text\":\"%s\",\"router\":%s}",
		esc, decision_json && *decision_json ? decision_json : "{}");
    ash_transcript_write(buf, 1, 0);
    free(red); free(esc); free(buf);
    return 0;
}

int
ash_transcript_agent(const char *kind, const char *extra_fields)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    common_fields(&buf, &len, &cap, kind);
    if (extra_fields && *extra_fields)
	ash_buf_add(&buf, &len, &cap, ",%s", extra_fields);
    ash_buf_add(&buf, &len, &cap, "}");
    ash_transcript_write(buf, 1, 1);
    free(buf);
    return 0;
}
