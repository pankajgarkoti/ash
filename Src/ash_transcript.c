/* ash_transcript.c - redacted JSONL transcripts, pure C.
 *
 * Two stores, matching the Python source of truth:
 *   sink:    ASH_TRANSCRIPT_DIR/<session>.jsonl   (command_* + router_decision)
 *   agent:   ASH_SESSIONS_DIR/<session>/transcript.jsonl (agent_* events)
 * agent_query/agent_done are written to both (append_audit); replies and
 * exec events are written to the agent store and, for the sink's benefit,
 * also mirrored there. Everything is redacted by the caller before it is
 * passed here. Sessions are per-pid unless ASH_SESSION_SHARED opts in.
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

static char  ash_sink_dir[512];
static char  ash_agent_dir[512];
static char  ash_session[256];
static int   ash_ready = 0;

const char *
ash_transcript_session(void)
{
    if (!ash_ready)
	ash_transcript_init();
    return ash_session;
}

void
ash_transcript_init(void)
{
    char *v;
    char *home;
    char *sess;
    char *shared;
    char buf[256];
    time_t now;
    struct tm *tm;

    /* Idempotent: ash_native_init() sets the exact per-pid session once;
     * ash_agent_turn() may call again but must not re-namespace it. */
    if (ash_ready)
	return;
    memset(ash_sink_dir, 0, sizeof(ash_sink_dir));
    memset(ash_agent_dir, 0, sizeof(ash_agent_dir));
    memset(ash_session, 0, sizeof(ash_session));

    v = ash_env("ASH_TRANSCRIPT_DIR");
    if (v && *v)
	snprintf(ash_sink_dir, sizeof(ash_sink_dir), "%s", v);
    else {
	home = ash_env("HOME");
	snprintf(ash_sink_dir, sizeof(ash_sink_dir), "%s/.local/state/ash/sessions",
		 home ? home : "/root");
	free(home);
    }
    free(v);
    v = ash_env("ASH_SESSIONS_DIR");
    if (v && *v)
	snprintf(ash_agent_dir, sizeof(ash_agent_dir), "%s", v);
    else
	snprintf(ash_agent_dir, sizeof(ash_agent_dir), "%s", ash_sink_dir);
    free(v);

    sess = ash_env("ASH_SESSION");
    shared = ash_env("ASH_SESSION_SHARED");
    if (sess && *sess) {
	if (shared && (!strcmp(shared, "1") || !strcasecmp(shared, "true") ||
		       !strcasecmp(shared, "yes"))) {
	    snprintf(ash_session, sizeof(ash_session), "%s", sess);
	} else {
	    snprintf(ash_session, sizeof(ash_session), "%s-%d", sess,
		     (int) getpid());
	}
    } else {
	now = time(NULL);
	tm = localtime(&now);
	if (tm)
	    strftime(buf, sizeof(buf), "ash-%Y%m%d", tm);
	else
	    snprintf(buf, sizeof(buf), "ash-00000000");
	snprintf(ash_session, sizeof(ash_session), "%s-%d", buf,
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
sink_path(char *out, size_t cap)
{
    snprintf(out, cap, "%s/%s.jsonl", ash_sink_dir, ash_session);
}

static void
agent_path(char *out, size_t cap)
{
    snprintf(out, cap, "%s/%s/transcript.jsonl",
	     ash_agent_dir, ash_session);
}

const char *
ash_transcript_sink_path(void)
{
    static char path[1024];
    if (!ash_ready)
	ash_transcript_init();
    sink_path(path, sizeof(path));
    return path;
}

int
ash_transcript_write(const char *object_json, int to_sink, int to_agent)
{
    char path[1024];
    if (!ash_ready)
	ash_transcript_init();
    if (!object_json || !*object_json)
	return -1;
    if (to_sink) {
	sink_path(path, sizeof(path));
	ensure_dir(ash_sink_dir);
	append_line(path, object_json);
    }
    if (to_agent) {
	char dir[1024];
	snprintf(dir, sizeof(dir), "%s/%s", ash_agent_dir, ash_session);
	ensure_dir(dir);
	agent_path(path, sizeof(path));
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
