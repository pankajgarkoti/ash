/* ash_unit_test.c - standalone C unit harness for the pure-C ash modules.
 *
 * Compiled with Src/ash_*.c (never ash_native.c, which is zsh-only) and a
 * stub HTTP transport. No network, no Python, no credentials on disk. Run:
 *   make ash-unit-test
 * or: gcc -I Src -o /tmp/opencode/ash_unit_test tools/ash_unit_test.c \
 *       Src/ash_util.c Src/ash_json.c Src/ash_config.c \
 *       Src/ash_provider.c Src/ash_policy.c Src/ash_transcript.c \
 *       Src/ash_display.c Src/ash_router.c Src/ash_agent.c \
 *       -lcurl -lsqlite3 -lm && /tmp/opencode/ash_unit_test
 *
 * Src/ash_policy.c is still on the link line for build stability but the C
 * loop no longer calls it. There is no policy layer and no keyword policy.
 * Src/ash_redact.c is no longer linked: agent text is carried verbatim.
 */
#include "ash_port.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static int checks = 0, failures = 0;
#define CHECK(c, m) do { checks++; if (c) { printf("PASS %s\n", (m)); } \
    else { printf("FAIL %s\n", (m)); failures++; } } while (0)

#define INSTR_DIRECTIVE \
    "On each task, use the shell to find and read instruction files."
#define SKILL_DIRECTIVE \
    "When a task matches a skill, use the shell to find the relevant SKILL.md, read it and follow it."

static char TMP[512];

static void
write_file(const char *path, const char *body)
{
    FILE *f = fopen(path, "w");
    if (!f) return;
    fputs(body, f);
    fclose(f);
}

static char *
read_file(const char *path)
{
    FILE *f = fopen(path, "r");
    static char buf[65536];
    size_t n;
    if (!f) return NULL;
    n = fread(buf, 1, sizeof(buf) - 1, f);
    fclose(f);
    buf[n] = '\0';
    return buf;
}

/* ---- stub HTTP transport ---- */
static char  stub_url[1024];
static char  stub_headers[16][1024];
static char  stub_body[262144];
static char  stub_response[65536];
static int   stub_nheaders;
static int   stub_calls;

static int
stub_http(const char *url, const char *const *headers, const char *body,
	  int timeout_s, char **out, char *err, size_t errcap)
{
    int i;
    (void) timeout_s;
    if (err && errcap) err[0] = '\0';
    snprintf(stub_url, sizeof(stub_url), "%s", url ? url : "");
    snprintf(stub_body, sizeof(stub_body), "%s", body ? body : "");
    stub_nheaders = 0;
    for (i = 0; headers && headers[i] && i < 16; i++) {
	snprintf(stub_headers[stub_nheaders], sizeof(stub_headers[0]), "%s",
		 headers[i]);
	stub_nheaders++;
    }
    stub_calls++;
    *out = ash_strdup(stub_response);
    return 0;
}

static int
headers_have(const char *needle)
{
    int i;
    for (i = 0; i < stub_nheaders; i++)
	if (strstr(stub_headers[i], needle))
	    return 1;
    return 0;
}

/* ---- scripted multi-turn stub (for the fix-and-rerun regression) ---- */
static char scripted[32][8192];
static int  scripted_n = 0, scripted_i = 0, scripted_calls = 0;

static int
scripted_http(const char *url, const char *const *headers, const char *body,
	      int timeout_s, char **out, char *err, size_t errcap)
{
    char *esc, json[16384];
    (void) url; (void) headers; (void) body; (void) timeout_s;
    if (err && errcap)
	err[0] = '\0';
    scripted_calls++;
    if (scripted_i >= scripted_n) {
	*out = ash_strdup("");
	return 0;
    }
    esc = ash_json_escape(scripted[scripted_i++]);
    snprintf(json, sizeof(json),
	     "{\"choices\":[{\"message\":{\"content\":\"%s\"}}]}", esc);
    free(esc);
    *out = ash_strdup(json);
    return 0;
}

/* ---- tests ---- */
static void set_agent_stub_env(int turns);
static void clear_agent_stub_env(void);
static char *exec_command_field(const char *sink, const char *marker);

/* The redactor is gone: a long slash/hyphen path reaches the transcript,
 * the tool element in the provider messages array and the display verbatim. */
static void
test_real_text_survives(void)
{
    static const char *path =
	"/home/pankajgarkoti/Desktop/notes/orchestrator/briefs/"
	"2026-12-03/ash-no-redactor.md";
    static const char *out =
	"cc: error in /usr/local/ash-wt/no-redactor-long-path/Src/ash_agent.c";
    ash_turn_result_t r;
    char *sink;

    ash_transcript_cmd_output("command_end", path, 1, 0, 0, out);
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && strstr(sink, path) && strstr(sink, out) &&
	  !strstr(sink, "[REDACTED]"),
	  "no-redactor: transcript keeps the long path and real output text");

    set_agent_stub_env(1);
    ash_http = stub_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":\"reply: read %s\\ndone\"}}]}",
	     path);
    memset(&r, 0, sizeof(r));
    ash_agent_turn(path, NULL, &r);
    CHECK(strstr(stub_body, path) && !strstr(stub_body, "[REDACTED]"),
	  "no-redactor: long path arrives intact in the messages array");
    CHECK(strstr(stub_body, out) && !strstr(stub_body, "[REDACTED]"),
	  "no-redactor: prior command output arrives intact in the tool element");
    CHECK(strstr(r.reply, path) && !strstr(r.reply, "[REDACTED]"),
	  "no-redactor: display reply carries the real path");
    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
}

static void
test_config(void)
{
    ash_config_t c;
    char rc[1024], path[600], keyfile[600], rcfile[600];
    snprintf(keyfile, sizeof(keyfile), "%s/keyfile", TMP);
    snprintf(rcfile, sizeof(rcfile), "%s/ashrc", TMP);
    /* One explicit rc file keeps discovery deterministic (no CWD/.ashrc). */
    snprintf(rc, sizeof(rc),
	     "ash_provider \"openai\"\n"
	     "ash_model \"gpt-4o#high\"\n"
	     "ash_base_url \"https://example.com/v1\"\n"
	     "ash_turns 3\n"
	     "ash_level L2\n"
	     "ash_debug on\n"
	     "ash_key \"TOPSECRET-XYZ\"\n");
    write_file(rcfile, rc);
    setenv("ASH_RC", rcfile, 1);
    setenv("HOME", TMP, 1);
    CHECK(ash_config_load(&c) == 0, "config: load ok");
    CHECK(!strcmp(c.provider, "openai") && !strcmp(c.base_url,
	  "https://example.com/v1"), "config: provider/base_url");
    CHECK(!strcmp(c.model, "gpt-4o") && !strcmp(c.effort, "high"),
	  "config: model spec split into id + effort");
    CHECK(c.turns == 3 && c.level == 2 && c.debug == 1,
	  "config: turns/level/debug from rc");
    CHECK(!strcmp(c.api_key, "TOPSECRET-XYZ"), "config: literal key resolved");
    CHECK(!strstr(c.err, "TOPSECRET"), "config: error text carries no secret");

    /* env precedence (ASH_* wins over .ashrc) */
    setenv("ASH_TURNS", "7", 1);
    setenv("ASH_LEVEL", "L3", 1);
    setenv("ASH_DEBUG", "0", 1);
    setenv("ASH_AGENT_MODEL", "opencode-go/hy4-flash#high", 1);
    CHECK(ash_config_load(&c) == 0 &&
	  c.turns == 7 && c.level == 3 && c.debug == 0 &&
	  !strcmp(c.model, "hy4-flash") && !strcmp(c.effort, "high"),
	  "config: ASH_* env overrides rc");
    unsetenv("ASH_TURNS"); unsetenv("ASH_LEVEL"); unsetenv("ASH_DEBUG");
    unsetenv("ASH_AGENT_MODEL");

    /* turns: unlimited by default, optional explicit bound with a generous
     * hard ceiling instead of the old 8. */
    setenv("ASH_TURNS", "9999", 1);
    CHECK(ash_config_load(&c) == 0 && c.turns == ASH_TURNS_HARD_CAP,
	  "config: explicit bound clamped to the hard ceiling, not 8");
    unsetenv("ASH_TURNS");
    {
	const char *words[] = { "unlimited", "0", "inf", "INFINITE", NULL };
	char norc[600];
	int i;
	for (i = 0; words[i]; i++) {
	    setenv("ASH_TURNS", words[i], 1);
	    CHECK(ash_config_load(&c) == 0 && c.turns == 0,
		  "config: unlimited/0/inf means no numeric ceiling");
	}
	unsetenv("ASH_TURNS");
	snprintf(norc, sizeof(norc), "%s/norc", TMP);
	write_file(norc, "ash_provider \"openai\"\n"
		   "ash_base_url \"https://example.com/v1\"\n");
	setenv("ASH_RC", norc, 1);
	CHECK(ash_config_load(&c) == 0 && c.turns == 0,
	      "config: absent ash_turns defaults to unlimited");
	setenv("ASH_RC", rcfile, 1);
    }
    setenv("ASH_LEVEL", "L9", 1);
    CHECK(ash_config_load(&c) != 0, "config: invalid level rejected");
    unsetenv("ASH_LEVEL");

    /* 0600-checked key file */
    write_file(keyfile, "FILESECRET\n");
    chmod(keyfile, 0600);
    snprintf(rc, sizeof(rc), "ash_key \"%s\"\n", keyfile);
    write_file(rcfile, rc);
    CHECK(ash_config_load(&c) == 0 && !strcmp(c.api_key, "FILESECRET"),
	  "config: 0600 key file read");
    chmod(keyfile, 0644);
    CHECK(ash_config_load(&c) != 0, "config: world-readable key file refused");
    CHECK(!strstr(c.err, "FILESECRET"),
	  "config: key-file error names mode, never contents");

    /* Leave a clean slate for the agent/display tests. */
    unlink(keyfile);
    snprintf(path, sizeof(path), "%s/.ashrc", TMP);
    unlink(path);
    unsetenv("ASH_RC");
}

static void
test_no_policy_and_no_keywords(void)
{
    ash_turn_result_t r;
    const char *dir = "/tmp/opencode/ash-nopolicy";
    char note[512], marker[512], *got, *sink;

    mkdir(dir, 0700);
    snprintf(note, sizeof(note), "%s/note.txt", dir);
    snprintf(marker, sizeof(marker), "%s/marker.txt", dir);
    write_file(note, "initial\n");
    unlink(marker);

    setenv("ASH_PROVIDER", "openai", 1);
    setenv("ASH_BASE_URL", "https://example.com/v1", 1);
    setenv("ASH_KEY", "TESTKEY", 1);
    setenv("ASH_MODEL", "test-model", 1);
    setenv("ASH_LEVEL", "L3", 1);
    setenv("ASH_TURNS", "4", 1);
    setenv("ASH_DEBUG", "1", 1);
    unsetenv("ASH_FAKE_REPLY");
    unsetenv("ASH_OFFLINE");
    ash_http = scripted_http;

    /* "commit this" used to be stopped after one read by keyword policy. */
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: checking state\npropose: cat %s", note);
    snprintf(scripted[1], sizeof(scripted[1]),
	     "reply: committed the change\n"
	     "propose: printf 'FOURTH\\n' >> %s\n"
	     "propose: wc -l < %s\n"
	     "done", note, note);
    /* The tool turn said done, so a final-reply turn follows it. */
    snprintf(scripted[2], sizeof(scripted[2]),
	     "reply: committed the change\ndone");
    scripted_n = 3; scripted_i = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("commit this", NULL, &r);
    CHECK(scripted_i == 3,
	  "no-keyword: 'commit this' ran to done, not stopped after one read");
    got = read_file(note);
    CHECK(got && strstr(got, "FOURTH"),
	  "no-policy: write after a read was proposed and executed");
    CHECK(strstr(r.reply, "reason=done") != NULL &&
	  strstr(r.reply, "reason=grounded") == NULL,
	  "no-keyword: stop on done only, no grounded stop exists");
    CHECK(strstr(r.reply, "committed the change") != NULL,
	  "reply: the model's own words are the final answer");

    /* A previously keyword-unmatched cleanup query still runs its write. */
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: made the marker\npropose: printf x > %s\n"
	     "done", marker);
    snprintf(scripted[1], sizeof(scripted[1]),
	     "reply: made the marker\ndone");
    scripted_n = 2; scripted_i = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("clean this up", NULL, &r);
    got = read_file(marker);
    CHECK(got && !strcmp(got, "x"),
	  "no-keyword: 'clean this up' proposal executed at L3");

    /* Audit is honest: no decision, risk or classification field is written. */
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && !strstr(sink, "\"decision\"") && !strstr(sink, "\"risk\""),
	  "audit: no policy decision or risk fields in the transcript");

    unsetenv("ASH_PROVIDER"); unsetenv("ASH_BASE_URL"); unsetenv("ASH_KEY");
    unsetenv("ASH_MODEL"); unsetenv("ASH_LEVEL"); unsetenv("ASH_TURNS");
    unsetenv("ASH_DEBUG");
}

static void
test_provider_framing(void)
{
    ash_config_t c;
    char err[512];
    char *text;

    ash_http = stub_http;
    memset(&c, 0, sizeof(c));
    snprintf(c.provider, sizeof(c.provider), "openai");
    snprintf(c.base_url, sizeof(c.base_url), "https://api.openai.com/v1");
    snprintf(c.model, sizeof(c.model), "gpt-4o");
    snprintf(c.effort, sizeof(c.effort), "high");
    snprintf(c.api_key, sizeof(c.api_key), "SECRET-KEY-1234");
    c.wire = ASH_WIRE_OPENAI; c.timeout = 30; c.offline = 0;
    unsetenv("ASH_FAKE_REPLY"); unsetenv("ASH_OFFLINE");
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":\"the answer\"}}]}");
    stub_calls = 0;
    text = ash_provider_call(&c, "SYS", "USR", err, sizeof(err));
    CHECK(text && !strcmp(text, "the answer"), "provider: openai content parsed");
    free(text);
    CHECK(stub_calls == 1 && strstr(stub_url, "/chat/completions"),
	  "provider: openai chat-completions URL");
    CHECK(strstr(stub_body, "\"model\":\"gpt-4o\"") &&
	  strstr(stub_body, "\"role\":\"system\"") &&
	  strstr(stub_body, "\"role\":\"user\"") &&
	  strstr(stub_body, "\"reasoning_effort\":\"high\""),
	  "provider: openai request framing");
    CHECK(headers_have("Authorization: Bearer SECRET-KEY-1234"),
	  "provider: Authorization header carries the key");
    CHECK(!strstr(err, "SECRET-KEY") && !strstr(stub_body, "SECRET-KEY"),
	  "provider: key never printed into body or errors");

    /* multi-part content array */
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":["
	     "{\"type\":\"text\",\"text\":\"part1 \"},"
	     "{\"type\":\"text\",\"text\":\"part2\"}]}}]}");
    text = ash_provider_call(&c, "SYS", "USR", err, sizeof(err));
    CHECK(text && !strcmp(text, "part1 part2"),
	  "provider: multi-part content joined");
    free(text);

    /* anthropic-native */
    memset(&c, 0, sizeof(c));
    snprintf(c.provider, sizeof(c.provider), "anthropic");
    snprintf(c.base_url, sizeof(c.base_url), "https://api.anthropic.com/v1");
    snprintf(c.model, sizeof(c.model), "claude-3-5-sonnet");
    snprintf(c.api_key, sizeof(c.api_key), "ANTHROPIC-SECRET");
    c.wire = ASH_WIRE_ANTHROPIC; c.timeout = 30;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"content\":[{\"type\":\"text\",\"text\":\"anthropic answer\"}]}");
    stub_calls = 0;
    text = ash_provider_call(&c, "SYS", "USR", err, sizeof(err));
    CHECK(text && !strcmp(text, "anthropic answer"),
	  "provider: anthropic content[0].text parsed");
    free(text);
    CHECK(strstr(stub_url, "/messages"), "provider: anthropic /messages URL");
    CHECK(headers_have("x-api-key: ANTHROPIC-SECRET") &&
	  headers_have("anthropic-version: 2023-06-01"),
	  "provider: anthropic x-api-key + version headers");
    CHECK(strstr(stub_body, "max_tokens") && strstr(stub_body, "\"system\"") &&
	  !strstr(stub_body, "reasoning_effort"),
	  "provider: anthropic body shape");

    /* ASH_OFFLINE refuses remote calls, no network, no secret in error */
    setenv("ASH_OFFLINE", "1", 1);
    c.offline = 1;
    stub_calls = 0;
    text = ash_provider_call(&c, "SYS", "USR", err, sizeof(err));
    CHECK(text == NULL && stub_calls == 0 &&
	  strstr(err, "ASH_OFFLINE") && !strstr(err, "ANTHROPIC-SECRET"),
	  "provider: ASH_OFFLINE refuses, key absent from error");
    free(text);
    unsetenv("ASH_OFFLINE");
    ash_http = ash_http_libcurl;
}

static void
test_router(void)
{
    struct { const char *t; const char *l; double c; } cases[] = {
	{ "hi", "command", 0.991 },
	{ "ls", "command", 0.99 },
	{ "git status", "command", 0.99 },
	{ "!ls", "command", 1.0 },
	{ "what's in this dir", "query", 0.85 },
	{ "?what's in this dir", "query", 1.0 },
	{ "clean this up", "query", 1.0 },
	{ "clean this up too", "query", 0.952 },
	{ "? create a scratch file at L0", "query", 1.0 },
	{ NULL, NULL, 0 }
    };
    int i, ok = 1;
    for (i = 0; cases[i].t; i++) {
	char label[32], via[64];
	double conf = 0;
	ash_router_parts(cases[i].t, label, sizeof(label), &conf, via,
			 sizeof(via));
	if (strcmp(label, cases[i].l) != 0 ||
	    (conf - cases[i].c > 0.0011 || cases[i].c - conf > 0.0011)) {
	    printf("  router mismatch: %-32s got %s/%.3f want %s/%.3f\n",
		   cases[i].t, label, conf, cases[i].l, cases[i].c);
	    ok = 0;
	}
    }
    CHECK(ok, "router: C hybrid+cnn matches Python on 10 labelled lines");
    {
	char *d = ash_router_route("what's in this dir");
	CHECK(d && strstr(d, "\"label\":\"query\"") &&
	      strstr(d, "\"confidence\"") && strstr(d, "\"via\":\"hybrid+cnn\""),
	      "router: decision JSON has label/confidence/via");
	free(d);
    }
    /* Regression: cnn_is_query() used to read lower[t] for the full
     * ASH_CNN_L width while lower held only strlen+1 bytes, so the label
     * depended on uninitialized heap bytes and "git status" flipped between
     * command and query across processes.  Churn the heap between calls and
     * require the same label every time. */
    {
	int k, stable = 1;
	char label[32], via[64], first[32];
	double conf;
	for (k = 0; k < 128; k++) {
	    size_t sz = (size_t) (32 + (k * 37) % 4096);
	    unsigned char *junk = (unsigned char *) malloc(sz);
	    if (junk) {
		memset(junk, (unsigned char) (k * 31 + 7), sz);
		free(junk);
	    }
	    ash_router_parts("git status", label, sizeof(label), &conf, via,
			     sizeof(via));
	    if (k == 0)
		snprintf(first, sizeof(first), "%s", label);
	    else if (strcmp(label, first) != 0)
		stable = 0;
	}
	CHECK(stable, "router: git status deterministic across 128 heap states");
	CHECK(!strcmp(first, "command"),
	      "router: git status is a command, not a query");
    }
}

static void
test_byte_exact_and_display(void)
{
    const char *cmd =
	"cat > /tmp/opencode/ash-unit-heredoc.txt <<'PYEOF'\n"
	"  alpha\n"
	"    beta\n"
	"      gamma\n"
	"PYEOF";
    char *one = ash_one_line(cmd);
    char *back = ash_unline(one);
    CHECK(back && !strcmp(back, cmd),
	  "byte-exact: one_line/unline round-trip preserves indentation");
    free(one); free(back);

    /* End to end: indented heredoc through tagging/parse/execution. */
    {
	char fake[2048];
	ash_turn_result_t r;
	char *got;
	snprintf(fake, sizeof(fake),
		 "reply: patched the file\n"
		 "propose: %s\n"
		 "done\n", cmd);
	setenv("ASH_FAKE_REPLY", fake, 1);
	setenv("ASH_LEVEL", "L3", 1);
	setenv("ASH_TURNS", "1", 1);
	unsetenv("ASH_OFFLINE");
	unlink("/tmp/opencode/ash-unit-heredoc.txt");
	memset(&r, 0, sizeof(r));
	ash_agent_turn("apply the indented patch", NULL, &r);
	got = read_file("/tmp/opencode/ash-unit-heredoc.txt");
	CHECK(got && !strcmp(got, "  alpha\n    beta\n      gamma\n"),
	      "byte-exact: heredoc executed with indentation intact");
	CHECK(strstr(r.reply, "> cat") && !strstr(r.reply, "more lines") &&
	      !strstr(r.reply, "      gamma") && !strstr(r.reply, "    beta"),
	      "display: multi-line command shown as one first line only");
	unsetenv("ASH_FAKE_REPLY"); unsetenv("ASH_LEVEL");
    }

    /* Normal vs debug display. */
    {
	ash_disp_event_t ev[2];
	char *b;
	memset(ev, 0, sizeof(ev));
	snprintf(ev[0].kind, sizeof(ev[0].kind), "exec");
	snprintf(ev[0].command, sizeof(ev[0].command), "echo NORMOUT");
	snprintf(ev[0].output, sizeof(ev[0].output), "NORMOUT");
	ev[0].exit_code = 0; ev[0].status_ok = 1;
	snprintf(ev[1].kind, sizeof(ev[1].kind), "reply");
	snprintf(ev[1].reply, sizeof(ev[1].reply), "all tidy now");
	b = ash_display_compose(ev, 2, 0, 1, "done", 1, 1, 1, 0, 0);
	CHECK(b && strstr(b, "> echo NORMOUT") && strstr(b, "all tidy now") &&
	      !strstr(b, "exit:") && !strstr(b, "[ash done]") &&
	      !strstr(b, "\n\n"),
	      "display normal: > command + one reply, no detail/blank line");
	free(b);
	b = ash_display_compose(ev, 2, 1, 1, "done", 1, 1, 1, 0, 0);
	CHECK(b && strstr(b, "ash: executed echo NORMOUT") &&
	      strstr(b, "exit: 0") && strstr(b, "NORMOUT") &&
	      strstr(b, "[ash done]"),
	      "display debug: exit code, output, [ash done]");
	free(b);
    }
}

static void
test_grounding_and_no_secret(void)
{
    ash_turn_result_t r;
    char *sink;
    setenv("ASH_FAKE_REPLY", "state: cd /elsewhere\nreply: which file?\ndone", 1);
    setenv("ASH_LEVEL", "L3", 1);
    setenv("ASH_TURNS", "1", 1);
    memset(&r, 0, sizeof(r));
    ash_agent_turn("fix that file", NULL, &r);
    CHECK(strstr(r.reply, "which file?"),
	  "grounding: unresolved referent asks, no invented command");
    CHECK(!strstr(r.reply, "cd /elsewhere"),
	  "state: is logged only, never applied or shown");
    unsetenv("ASH_FAKE_REPLY"); unsetenv("ASH_LEVEL"); unsetenv("ASH_TURNS");

    /* no secret in stdout/transcript: run a turn with a key in the config */
    setenv("ASH_KEY", "NEVER-PRINT-ME", 1);
    setenv("ASH_FAKE_REPLY", "reply: ok\ndone", 1);
    setenv("ASH_LEVEL", "L1", 1);
    memset(&r, 0, sizeof(r));
    ash_agent_turn("hello", NULL, &r);
    CHECK(!strstr(r.reply, "NEVER-PRINT-ME"),
	  "no-secret: key absent from composed reply");
    sink = read_file(ash_transcript_sink_path());
    CHECK(!sink || !strstr(sink, "NEVER-PRINT-ME"),
	  "no-secret: key absent from transcript");
    unsetenv("ASH_KEY"); unsetenv("ASH_FAKE_REPLY"); unsetenv("ASH_LEVEL");
}

/* Bug-2 regression: a fix-and-rerun task must complete inside the turn bound
 * (one verification, then the edit, then the run, self-stop on done) and a
 * turn that only re-reads an already-read file must not waste a provider call. */
static void
test_fix_and_rerun(void)
{
    const char *dir = "/tmp/opencode/ash-fixrr";
    char script[512];
    ash_turn_result_t r;
    char *got;

    mkdir(dir, 0700);
    snprintf(script, sizeof(script), "%s/report.sh", dir);
    write_file(script, "echo $((1 + ))\n");   /* broken script */

    setenv("ASH_PROVIDER", "openai", 1);
    setenv("ASH_BASE_URL", "https://example.com/v1", 1);
    setenv("ASH_KEY", "TESTKEY", 1);
    setenv("ASH_MODEL", "test-model", 1);
    setenv("ASH_LEVEL", "L3", 1);
    setenv("ASH_TURNS", "4", 1);
    setenv("ASH_DEBUG", "1", 1);
    unsetenv("ASH_FAKE_REPLY");
    unsetenv("ASH_OFFLINE");

    /* Scenario A: verify once, then a one-line fix + the run, then done. */
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: checking the report\npropose: cat %s", script);
    snprintf(scripted[1], sizeof(scripted[1]),
	     "reply: total revenue is 42\n"
	     "propose: printf 'echo 42\\n' > %s\n"
	     "propose: sh %s\n"
	     "done", script, script);
    snprintf(scripted[2], sizeof(scripted[2]),
	     "reply: total revenue is 42\ndone");
    scripted_n = 3; scripted_i = 0;
    ash_http = scripted_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("fix report.sh and run it again. report the total revenue",
		   NULL, &r);
    CHECK(scripted_i == 3,
	  "fix-and-rerun: two tool turns plus the final-reply turn (bound 4)");
    CHECK(strstr(r.reply, "[ash done] turns=3/4 reason=done") != NULL,
	  "fix-and-rerun: self-stop on done inside the bound");
    CHECK(strstr(r.reply, "total revenue is 42") != NULL,
	  "fix-and-rerun: grounded final sentence");
    CHECK(strstr(r.reply, "ash: executed sh") != NULL,
	  "fix-and-rerun: edit and run both executed");
    got = read_file(script);
    CHECK(got && strstr(got, "echo 42") != NULL,
	  "fix-and-rerun: one-line edit actually applied to the file");

    /* Scenario B (owner live-drive parity): an exact duplicate proposal is
     * NOT completion. It is suppressed and the loop CONTINUES to pending
     * writes. There is no keyword grounded stop to end the query early. */
    {
	const char *wdir = "/tmp/opencode/ash-writes";
	char note[512];
	mkdir(wdir, 0700);
	snprintf(note, sizeof(note), "%s/note.txt", wdir);
	write_file(note, "initial\n");

	snprintf(scripted[0], sizeof(scripted[0]),
		 "reply: Checking scratch/note.txt.\npropose: cat %s", note);
	snprintf(scripted[1], sizeof(scripted[1]),
		 "reply: I will add the lines.\npropose: cat %s", note);
	snprintf(scripted[2], sizeof(scripted[2]),
		 "reply: The file now has 3 lines.\n"
		 "propose: printf 'FOURTH\\n' >> %s\n"
		 "propose: printf 'FIFTH\\n' >> %s\n"
		 "propose: wc -l < %s\n"
		 "done", note, note, note);
	snprintf(scripted[3], sizeof(scripted[3]),
		 "reply: The file now has 3 lines.\ndone");
	scripted_n = 4; scripted_i = 0;
	memset(&r, 0, sizeof(r));
	ash_agent_turn("In scratch/note.txt, add a line called FOURTH using "
		       "one command, then add a line called FIFTH using a "
		       "second command, then report the line count and stop.",
		       NULL, &r);
	CHECK(scripted_i == 4,
	      "duplicate: NOT completion, loop continued to the pending writes");
	got = read_file(note);
	CHECK(got && strstr(got, "FOURTH") && strstr(got, "FIFTH"),
	      "duplicate: FOURTH and FIFTH actually written to the file");
	CHECK(strstr(r.reply, "reason=done") != NULL &&
	      strstr(r.reply, "reason=grounded") == NULL,
	      "no-keyword: stopped on done, no grounded stop before writes");
	CHECK(strstr(r.reply, "3 lines") != NULL,
	      "duplicate: final answer comes from the model's reply");
	CHECK(strstr(r.reply, "wc -l") != NULL,
	      "duplicate: reporting read executed after the writes");
    }

    /* Scenario C: a listing query is not classified by keywords. A second,
     * distinct listing is admitted and executed, and only done stops the loop.
     * The final answer is the model's own words, not a canned phrase. */
    {
	char rdir[700];
	snprintf(rdir, sizeof(rdir), "%s/ro", TMP);
	mkdir(rdir, 0700);
	{
	    char f[900];
	    snprintf(f, sizeof(f), "%s/README.md", rdir); write_file(f, "x");
	    snprintf(f, sizeof(f), "%s/sales_report.py", rdir);
	    write_file(f, "x");
	    snprintf(f, sizeof(f), "%s/scratch", rdir); write_file(f, "x");
	}
	setenv("ASH_DEBUG", "0", 1);
	snprintf(scripted[0], sizeof(scripted[0]),
		 "reply: listing the directory\npropose: ls -1A %s", rdir);
	snprintf(scripted[1], sizeof(scripted[1]),
		 "reply: README.md, sales_report.py and scratch are present\n"
		 "propose: ls -la %s\n"
		 "done", rdir);
	scripted_n = 2; scripted_i = 0;
	memset(&r, 0, sizeof(r));
	ash_agent_turn("what files are in this directory", NULL, &r);
	CHECK(scripted_i == 2,
	      "no-keyword: listing query ran to done, no one-command suppression");
	CHECK(strstr(r.reply, "> ls -1A") && strstr(r.reply, "> ls -la"),
	      "no-policy: both distinct listing commands executed");
	CHECK(strstr(r.reply, "README.md") && strstr(r.reply, "sales_report.py") &&
	      strstr(r.reply, "scratch"),
	      "reply: model's answer names the actual files");
	CHECK(strstr(r.reply, "are present") != NULL,
	      "reply: model's own words, no canned listing phrase");
    }

    unsetenv("ASH_PROVIDER"); unsetenv("ASH_BASE_URL"); unsetenv("ASH_KEY");
    unsetenv("ASH_MODEL"); unsetenv("ASH_LEVEL"); unsetenv("ASH_TURNS");
    unsetenv("ASH_DEBUG");
    ash_http = ash_http_libcurl;
}

/* Third-parity nit: ASH_TRANSCRIPT_DIR/ASH_SESSIONS_DIR exported from .zshrc
 * (after init) must be honoured, while the per-pid session id stays fixed. */
static void
test_lazy_transcript_dirs(void)
{
    char newdir[700], sinkfile[1024], before[256], after[256];
    const char *sess_before, *sess_after, *p;
    char *orig = ash_env("ASH_TRANSCRIPT_DIR");

    sess_before = ash_transcript_session();
    snprintf(before, sizeof(before), "%s", sess_before);

    snprintf(newdir, sizeof(newdir), "%s/lazy-sink", TMP);
    mkdir(newdir, 0700);
    setenv("ASH_TRANSCRIPT_DIR", newdir, 1);

    sess_after = ash_transcript_session();
    snprintf(after, sizeof(after), "%s", sess_after);
    CHECK(!strcmp(before, after),
	  "lazy dirs: per-pid session id stays fixed at init");

    p = ash_transcript_sink_path();
    CHECK(strstr(p, newdir) != NULL,
	  "lazy dirs: sink path resolves from current env, not init snapshot");

    snprintf(sinkfile, sizeof(sinkfile), "%s/%s.jsonl", newdir, before);
    ash_transcript_cmd("command_start", "lazy-dir-check", 0, 0, 0);
    CHECK(read_file(sinkfile) != NULL,
	  "lazy dirs: .zshrc-style export honoured on first write");

    if (orig) {
	setenv("ASH_TRANSCRIPT_DIR", orig, 1);
	free(orig);
    } else {
	unsetenv("ASH_TRANSCRIPT_DIR");
    }
}

/* Final aesthetic parity: a proposal that batches several newline-separated
 * commands (not a heredoc) shows one "> " line per command, in order. A
 * genuine heredoc or a very long single command keeps the bounded summary. */
static void
test_batched_command_display(void)
{
    ash_disp_event_t ev[1];
    char *b;

    memset(ev, 0, sizeof(ev));
    snprintf(ev[0].kind, sizeof(ev[0].kind), "exec");
    ev[0].exit_code = 0;
    ev[0].status_ok = 1;
    snprintf(ev[0].output, sizeof(ev[0].output), "3");

    snprintf(ev[0].command, sizeof(ev[0].command),
	     "printf FOURTH\nprintf FIFTH\nwc -l");
    b = ash_display_compose(ev, 1, 0, 1, "done", 1, 1, 1, 0, 0);
    CHECK(b && strstr(b, "> printf FOURTH") && strstr(b, "> printf FIFTH") &&
	  strstr(b, "> wc -l"),
	  "batch: one > line per newline-separated command");
    CHECK(b && !strstr(b, "more lines"),
	  "batch: no bounded summary for a plain command batch");
    {
	int order = 0;
	if (b) {
	    const char *a = strstr(b, "> printf FOURTH");
	    const char *c = strstr(b, "> printf FIFTH");
	    const char *d = strstr(b, "> wc -l");
	    order = a && c && d && a < c && c < d;
	}
	CHECK(order, "batch: commands displayed in the original order");
    }
    free(b);

    /* Heredoc shows only the start of the command, no count suffix. */
    snprintf(ev[0].command, sizeof(ev[0].command),
	     "cat > /tmp/opencode/ash-unit-hd.txt <<'PYEOF'\n"
	     "  alpha\n    beta\n      gamma\nPYEOF");
    b = ash_display_compose(ev, 1, 0, 1, "done", 1, 1, 1, 0, 0);
    CHECK(b && strstr(b, "> cat") && !strstr(b, "more lines") &&
	  !strstr(b, "    beta"),
	  "heredoc: first line only, no count suffix");
    free(b);

    /* A very long single command stays a single bounded > line. */
    {
	char longcmd[300];
	memset(longcmd, 'x', sizeof(longcmd) - 1);
	longcmd[sizeof(longcmd) - 1] = '\0';
	snprintf(ev[0].command, sizeof(ev[0].command), "%s", longcmd);
	b = ash_display_compose(ev, 1, 0, 1, "done", 1, 1, 1, 0, 0);
	CHECK(b && !strncmp(b, "> ", 2) && !strstr(b, "\n> ") &&
	      !strstr(b, "more lines"),
	      "long single command: one bounded > line, no split");
	free(b);
    }
}

/* ---- ordered messages array regression ---- */
static void
test_messages_array(void)
{
    ash_config_t c;
    ash_msg_t msgs[5];
    char *out = NULL, err[256];
    memset(msgs, 0, sizeof(msgs));
    char body1[65536], body2[65536];
    int i;

    memset(&c, 0, sizeof(c));
    snprintf(c.provider, sizeof(c.provider), "openai");
    snprintf(c.model, sizeof(c.model), "stub-model");
    snprintf(c.effort, sizeof(c.effort), "high");
    snprintf(c.base_url, sizeof(c.base_url), "http://stub/v1");
    c.wire = ASH_WIRE_OPENAI;
    c.timeout = 30;

    /* A 3-element history: system, user request, one tool result with output
     * text. */
    snprintf(msgs[0].role, sizeof(msgs[0].role), "system");
    msgs[0].content = ash_strdup("SYSTEM RULES");
    snprintf(msgs[1].role, sizeof(msgs[1].role), "user");
    msgs[1].content = ash_strdup("fix the build");
    snprintf(msgs[2].role, sizeof(msgs[2].role), "assistant");
    msgs[2].content = ash_strdup("reply: checking\npropose: make test");
    snprintf(msgs[3].role, sizeof(msgs[3].role), "tool");
    msgs[3].content = ash_strdup(
	"command: make test\nexit_code: 2\noutput:\n"
	"src/main.c:9: error: implicit declaration of function 'ledger_total'");

    ash_http = stub_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":\"reply: done\"}}]}");
    out = ash_provider_call_messages(&c, msgs, 4, err, sizeof(err));
    CHECK(out && !strcmp(out, "reply: done"),
	  "array: call returns parsed assistant text");
    free(out);
    snprintf(body1, sizeof(body1), "%s", stub_body);
    CHECK(strstr(body1, "\"messages\":[") != NULL,
	  "array: request body has a messages array");
    CHECK(strstr(body1, "SYSTEM RULES") && strstr(body1, "fix the build") &&
	  strstr(body1, "implicit declaration of function") &&
	  strstr(body1, "exit_code: 2"),
	  "array: system, request, assistant text and command output all present");
    {
	/* Count role elements. */
	int roles = 0;
	const char *p = body1;
	while ((p = strstr(p, "\"role\":")) != NULL) { roles++; p += 7; }
	CHECK(roles == 4, "array: exactly four ordered role elements");
    }

    /* Append a new turn, keeping the first four elements byte-identical. */
    snprintf(msgs[4].role, sizeof(msgs[4].role), "assistant");
    msgs[4].content = ash_strdup("reply: fixed\ndone");
    out = ash_provider_call_messages(&c, msgs, 5, err, sizeof(err));
    free(out);
    snprintf(body2, sizeof(body2), "%s", stub_body);
    CHECK(strstr(body2, "SYSTEM RULES") != NULL &&
	  strstr(body2, "fix the build") != NULL,
	  "array: earlier elements survive the next call");
    {
	int roles = 0;
	const char *p = body2;
	while ((p = strstr(p, "\"role\":")) != NULL) { roles++; p += 7; }
	CHECK(roles == 5, "array: fifth call has five ordered role elements");
    }
    CHECK(strstr(body2, "reply: fixed") != NULL,
	  "array: newly appended assistant text is present");
    /* Byte-stable prefix: the messages array of call 1, up to (but not
     * including) its closing bracket, must be an exact byte prefix of
     * call 2's array.  Call 2 appends only NEW elements after it. */
    {
	const char *a = strstr(body1, "\"messages\":[");
	const char *b = strstr(body2, "\"messages\":[");
	size_t prefix_len = 0;
	CHECK(a && b, "array: both calls carry a messages array");
	if (a && b) {
	    const char *end = strstr(a, "],\"reasoning_effort\"");
	    if (end)
		prefix_len = (size_t) (end - a);
	    CHECK(prefix_len > 0 && !strncmp(a, b, prefix_len),
		  "array: earlier elements byte-identical across calls (cacheable)");
	    CHECK(b[prefix_len] == ',',
		  "array: call2 appends new elements after the stable prefix");
	}
    }
    /* Anthropic /messages shape: system is lifted into the top-level
     * "system" field, the remaining elements stay ordered in "messages". */
    memset(&c, 0, sizeof(c));
    snprintf(c.provider, sizeof(c.provider), "anthropic");
    snprintf(c.base_url, sizeof(c.base_url), "http://stub/v1");
    snprintf(c.model, sizeof(c.model), "claude-test");
    c.wire = ASH_WIRE_ANTHROPIC;
    c.timeout = 30;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"content\":[{\"type\":\"text\",\"text\":\"ok\"}]}");
    out = ash_provider_call_messages(&c, msgs, 4, err, sizeof(err));
    free(out);
    CHECK(strstr(stub_url, "/messages") != NULL,
	  "array: anthropic /messages URL");
    CHECK(strstr(stub_body, "\"system\":\"SYSTEM RULES\"") != NULL &&
	  strstr(stub_body, "\"messages\":[") != NULL,
	  "array: anthropic keeps system as the top-level system field");
    {
	int roles = 0;
	const char *p = stub_body;
	while ((p = strstr(p, "\"role\":")) != NULL) { roles++; p += 7; }
	CHECK(roles == 3,
	      "array: anthropic messages array keeps the 3 non-system elements");
    }
    CHECK(strstr(stub_body, "implicit declaration of function") != NULL,
	  "array: anthropic shape still carries command output text");

    for (i = 0; i < 5; i++)
	free(msgs[i].content);
}

/* ---- command output text stored in transcript, bounded ---- */
static void
test_command_output_in_transcript(void)
{
    char sink[600], sess[600], line[16384];
    FILE *f;
    int found = 0, j;
    size_t k;
    snprintf(sink, sizeof(sink), "%s/sink", TMP);
    snprintf(sess, sizeof(sess), "%s/sessions", TMP);
    setenv("ASH_TRANSCRIPT_DIR", sink, 1);
    setenv("ASH_SESSIONS_DIR", sess, 1);
    setenv("ASH_SESSION", "ash-unit-output", 1);
    setenv("ASH_SESSION_SHARED", "1", 1);
    ash_transcript_init();
    ash_transcript_cmd("command_start", "make test", 0, 0, 0);
    ash_transcript_cmd_output("command_end", "make test", 1, 2, 0,
	"cc: error: undefined reference to ledger_validate");
    {
	f = fopen(ash_transcript_sink_path(), "r");
	if (f) {
	    while (fgets(line, sizeof(line), f))
		if (strstr(line, "undefined reference to ledger_validate") &&
		    strstr(line, "\"output\""))
		    found = 1;
	    fclose(f);
	}
    CHECK(found, "transcript: command output text is stored in the sink");
    }

    /* Streaming command output is capped with an explicit marker. */
    {
	char big[12000];
	/* Realistic compiler-error lines, with the streaming cap asserted
	 * below; the text is stored verbatim. */
	big[0] = '\0'; k = 0;
	for (j = 0; j < 300 && k + 64 < sizeof(big); j++)
	    k += (size_t) snprintf(big + k, sizeof(big) - k,
				   "cc: error at line %d: bad value here\n", j);
	ash_transcript_cmd_output("command_end", "tail -f /var/log/syslog", 1, 0,
				  0, big);
	f = fopen(ash_transcript_sink_path(), "r");
	found = 0;
	if (f) {
	    while (fgets(line, sizeof(line), f))
		if (strstr(line, "output capped"))
		    found = 1;
	    fclose(f);
	}
	CHECK(found, "transcript: live tail -f output is capped with a marker");
    }
}

/* ---- body-capturing multi-turn stub (byte-stable prefix regression) ---- */
static char capture_bodies[32][65536];
static char capture_replies[32][4096];
static int  capture_n = 0, capture_reply_n = 0;

static int
capture_http(const char *url, const char *const *headers, const char *body,
	     int timeout_s, char **out, char *err, size_t errcap)
{
    char *esc, json[16384];
    int i;
    (void) url; (void) headers; (void) timeout_s;
    if (err && errcap)
	err[0] = '\0';
    if (capture_n < 32)
	snprintf(capture_bodies[capture_n], sizeof(capture_bodies[0]),
		 "%s", body ? body : "");
    capture_n++;
    i = capture_n - 1;
    if (i >= capture_reply_n)
	i = capture_reply_n - 1;
    if (i < 0)
	i = 0;
    esc = ash_json_escape(capture_replies[i]);
    snprintf(json, sizeof(json),
	     "{\"choices\":[{\"message\":{\"content\":\"%s\"}}]}", esc);
    free(esc);
    *out = ash_strdup(json);
    return 0;
}

static void
set_agent_stub_env(int turns)
{
    char t[32];
    setenv("ASH_PROVIDER", "openai", 1);
    setenv("ASH_BASE_URL", "http://stub/v1", 1);
    setenv("ASH_KEY", "TESTKEY", 1);
    setenv("ASH_MODEL", "stub-model", 1);
    setenv("ASH_LEVEL", "L3", 1);
    snprintf(t, sizeof(t), "%d", turns);
    setenv("ASH_TURNS", t, 1);
    unsetenv("ASH_FAKE_REPLY");
    unsetenv("ASH_OFFLINE");
    unsetenv("ASH_DEBUG");
}

static void
clear_agent_stub_env(void)
{
    unsetenv("ASH_PROVIDER"); unsetenv("ASH_BASE_URL"); unsetenv("ASH_KEY");
    unsetenv("ASH_MODEL"); unsetenv("ASH_LEVEL"); unsetenv("ASH_TURNS");
}

/* A provider that answers in untagged prose used to spend three turns and
 * end with an empty ASH_REPLY. The pane then said "provider returned no
 * text" even though the provider sent text. */
static void
test_untagged_provider_text(void)
{
    ash_turn_result_t r;
    char *sink;
    int i;

    ash_transcript_set_session("ash-unit-untagged");
    set_agent_stub_env(0);
    ash_http = scripted_http;
    scripted_n = 3; scripted_i = 0;
    for (i = 0; i < 3; i++)
	snprintf(scripted[i], sizeof(scripted[i]),
		 "The inference endpoint is the configured opencode-go endpoint.");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("no i mean the one that opencode calls by default for inference",
		   NULL, &r);
    CHECK(scripted_i == 3,
	  "untagged: three provider turns were spent before the stall");
    CHECK(strstr(r.reply, "The inference endpoint is the configured") != NULL,
	  "untagged: provider text is the final reply, not a bare no-reply");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && strstr(sink, "\"kind\":\"agent_done\"") &&
	  strstr(sink, "\"reason\":\"duplicate-stall\""),
	  "untagged: honest duplicate-stall audit is kept");
    CHECK(sink && strstr(sink, "\"kind\":\"protocol_no_action\""),
	  "untagged: empty protocol parse is audited, not silent");
    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
}

/* Regression 1: an owner-typed plain `make` going red, then a query. The
 * sink command_end must carry output and the REAL provider request body
 * must carry the red compiler text in a tool element, in chronological
 * order with the query input. */
static void
test_make_red_reaches_array(void)
{
    const char *red =
	"cc -std=c11 -Wall -Wextra -Werror -O2 -o bin/ledger src/main.c src/ledger.c\n"
	"cc1: all warnings being treated as errors\n"
	"src/main.c:11:29: error: implicit declaration of function 'ledger_total'\n"
	"/usr/bin/ld: undefined reference to 'ledger_validate'\n"
	"make: *** [Makefile:10: bin/ledger] Error 1";
    ash_turn_result_t r;
    char *sink;

    ash_transcript_cmd("command_start", "make", 0, 0, 0);
    ash_transcript_cmd_output("command_end", "make", 1, 2, 0, red);
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && strstr(sink, "\"output\"") &&
	  strstr(sink, "implicit declaration of function"),
	  "make-red: sink command_end carries the red compiler output");
    CHECK(sink && strstr(sink, "\"kind\":\"command_end\"") != NULL &&
	  strstr(sink, "\"exit_code\":2") != NULL,
	  "make-red: sink record is a well-formed command_end");

    set_agent_stub_env(1);
    ash_http = stub_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":\"reply: done\\ndone\"}}]}");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("fix the ledger build", NULL, &r);
    CHECK(strstr(stub_body, "implicit declaration of function") != NULL,
	  "make-red: provider array carries the red compiler text");
    CHECK(strstr(stub_body, "undefined reference") != NULL,
	  "make-red: undefined reference text present in the array");
    CHECK(strstr(stub_body, "Command:\\nmake\\n\\nOutput:\\n") != NULL,
	  "make-red: owner command is a USER element with Command:/Output: framing");
    CHECK(strstr(stub_body, "fix the ledger build") != NULL,
	  "make-red: query input is a separate user element");
    {
	const char *c = strstr(stub_body, "Command:\\nmake");
	const char *q = strstr(stub_body, "fix the ledger build");
	CHECK(c && q && c < q,
	      "make-red: owner command element precedes the query (chronological)");
    }
    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
}

/* Regression 2: prior-session history is reconstructed as REAL ordered
 * elements, chronological, with query input, query OUTPUT (agent_reply)
 * and agent_exec command output all present. */
static void
test_prior_history_chronological(void)
{
    ash_turn_result_t r;
    static const char *events[] = {
	"{\"kind\":\"command_start\",\"text\":\"echo PLAIN-MARK-A\"}",
	"{\"kind\":\"command_end\",\"text\":\"echo PLAIN-MARK-A\","
	"\"output\":\"PLAIN-MARK-A\",\"exit_code\":0}",
	"{\"kind\":\"agent_query\",\"text\":\"QUERY-MARK-B\"}",
	"{\"kind\":\"agent_reply\",\"text\":\"REPLY-MARK-C\"}",
	"{\"kind\":\"agent_exec\",\"command\":\"echo EXEC-MARK-D\","
	"\"output\":\"EXEC-MARK-D\",\"exit_code\":0}",
	"{\"kind\":\"command_start\",\"text\":\"echo PLAIN-MARK-E\"}",
	"{\"kind\":\"command_end\",\"text\":\"echo PLAIN-MARK-E\","
	"\"output\":\"PLAIN-MARK-E\",\"exit_code\":0}",
	NULL
    };
    static const char *markers[] = {
	"PLAIN-MARK-A", "QUERY-MARK-B", "REPLY-MARK-C",
	"EXEC-MARK-D", "PLAIN-MARK-E", "QUERY-MARK-F", NULL
    };
    int i, ok = 1;
    long prev = -1;

    for (i = 0; events[i]; i++)
	ash_transcript_write(events[i], 1, 0);

    set_agent_stub_env(1);
    ash_http = stub_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":\"reply: done\\ndone\"}}]}");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("QUERY-MARK-F", NULL, &r);

    for (i = 0; markers[i]; i++) {
	const char *p = strstr(stub_body, markers[i]);
	long at = p ? (long) (p - stub_body) : -1;
	if (at < 0 || at <= prev)
	    ok = 0;
	prev = at;
    }
    CHECK(ok,
	  "prior history: all six markers present in strictly chronological order");
    CHECK(strstr(stub_body, "\"role\":\"assistant\",\"content\":\"REPLY-MARK-C\"") != NULL,
	  "prior history: agent_reply is a real assistant element");
    CHECK(strstr(stub_body, "command: echo EXEC-MARK-D") != NULL &&
	  strstr(stub_body, "EXEC-MARK-D") != NULL,
	  "prior history: agent_exec output is a real tool element");
    CHECK(strstr(stub_body, "prior cmd |") == NULL &&
	  strstr(stub_body, "prior query=") == NULL,
	  "prior history: no flat reverse-ordered data blob remains");
    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
}

/* Regression 3: byte-stable prefix still holds across agent turns. */
static void
test_agent_byte_stable_prefix(void)
{
    ash_turn_result_t r;
    const char *a, *b, *end;
    size_t plen;

    set_agent_stub_env(2);
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "reply: checking\npropose: echo TURN1-OUT");
    snprintf(capture_replies[1], sizeof(capture_replies[1]),
	     "reply: done\ndone");
    capture_reply_n = 2;
    capture_n = 0;
    ash_http = capture_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("fix the outputs", NULL, &r);
    CHECK(capture_n == 2, "agent prefix: two provider calls captured");
    a = strstr(capture_bodies[0], "\"messages\":[");
    b = strstr(capture_bodies[1], "\"messages\":[");
    end = a ? strstr(a, "],\"reasoning_effort\"") : NULL;
    plen = (a && end) ? (size_t) (end - a) : 0;
    CHECK(plen > 0 && b && !strncmp(a, b, plen),
	  "agent prefix: earlier elements byte-identical across turns (cacheable)");
    CHECK(b && b[plen] == ',',
	  "agent prefix: turn 2 appends only NEW elements after the prefix");
    CHECK(strstr(capture_bodies[1], "TURN1-OUT") != NULL,
	  "agent prefix: turn 1 command output text is in turn 2 array");
    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
}

/* Regression: no numeric ceiling. Twelve distinct commands, then done. With
 * the old ASH_MAX_TURNS=8 the loop would have stopped at turn 8 with a fake
 * max-turns reason. Here ASH_TURNS is absent, so the default must keep the
 * agent working until done. The ordered messages array must grow past turn 8
 * while every earlier element stays byte-identical. */
static void
test_unlimited_turns_past_eight(void)
{
    ash_turn_result_t r;
    char mark[64];
    char *sink;
    const char *a, *b, *end, *prev;
    size_t plen;
    long elements, n;
    int i, ok = 1;

    set_agent_stub_env(0);
    unsetenv("ASH_TURNS");           /* absent means no numeric ceiling */
    setenv("ASH_DEBUG", "1", 1);
    for (i = 1; i <= 12; i++) {
	snprintf(mark, sizeof(mark), "UNLIMITED-MARK-%02d", i);
	snprintf(capture_replies[i - 1], sizeof(capture_replies[0]),
		 "reply: step %02d recorded\npropose: echo %s", i, mark);
    }
    snprintf(capture_replies[12], sizeof(capture_replies[0]),
	     "reply: all twelve steps recorded\ndone");
    capture_reply_n = 13;
    capture_n = 0;
    ash_http = capture_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("add twelve markers and report when all are done", NULL, &r);

    CHECK(capture_n == 13,
	  "unlimited: loop ran 13 turns, well past the old 8-turn ceiling");
    CHECK(strstr(r.reply, "[ash done] turns=13 reason=done") != NULL &&
	  strstr(r.reply, "max_turns") == NULL,
	  "unlimited: stop line carries no fake max_turns");

    for (i = 0; i < capture_n - 1; i++) {
	a = strstr(capture_bodies[i], "\"messages\":[");
	b = strstr(capture_bodies[i + 1], "\"messages\":[");
	end = a ? strstr(a, "],\"reasoning_effort\"") : NULL;
	plen = (a && end) ? (size_t) (end - a) : 0;
	if (!plen || !b || strncmp(a, b, plen) || b[plen] != ',')
	    ok = 0;
    }
    CHECK(ok, "unlimited: byte-stable messages prefix across all 13 turns");

    elements = 0;
    for (i = 0; i < capture_n - 1; i++) {
	prev = capture_bodies[i];
	n = 0;
	while ((prev = strstr(prev, "\"role\":")) != NULL) {
	    n++;
	    prev += 8;
	}
	if (n <= elements)
	    ok = 0;
	elements = n;
    }
    CHECK(ok && elements >= 10,
	  "unlimited: ordered element array keeps growing after turn 8");

    ok = 1;
    prev = capture_bodies[12];
    for (i = 1; i <= 12; i++) {
	const char *p;
	snprintf(mark, sizeof(mark), "UNLIMITED-MARK-%02d", i);
	p = strstr(prev, mark);
	if (!p) { ok = 0; break; }
	prev = p;
    }
    CHECK(ok, "unlimited: all twelve earlier elements survive in order");

    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && strstr(sink, "\"max_turns\":\"unlimited\"") != NULL,
	  "unlimited: agent_done audit says unlimited, not a fake number");
    CHECK(sink && strstr(sink, "\"reason\":\"done\"") != NULL,
	  "unlimited: agent_done keeps the reason field");

    ash_http = ash_http_libcurl;
    unsetenv("ASH_DEBUG");
    clear_agent_stub_env();
}

/* Regression 4: live-command detection, hard cap and verbatim text. */
/* The zsh binary installs an in-process executor; the standalone harness
 * must dispatch to a hook when set and keep the /bin/sh fallback when not. */
static int hook_calls = 0;
static char hook_cmd[256];
static char hook_out[64];

static int
stub_exec(const char *cmd, char *out, size_t cap, int timeout_s)
{
    (void) timeout_s;
    hook_calls++;
    snprintf(hook_cmd, sizeof(hook_cmd), "%s", cmd ? cmd : "");
    if (out && cap)
	snprintf(out, cap, "%s", hook_out);
    return 7;
}

static void
test_exec_hook(void)
{
    char out[128];
    int rc;

    hook_calls = 0;
    hook_cmd[0] = '\0';
    snprintf(hook_out, sizeof(hook_out), "HOOK-OUT");
    ash_set_exec_hook(stub_exec);
    rc = ash_run_command("cd /tmp && export MARK=1", out, sizeof(out), 3);
    CHECK(rc == 7, "exec hook: hook's real exit code is returned");
    CHECK(hook_calls == 1, "exec hook: called exactly once");
    CHECK(!strcmp(hook_cmd, "cd /tmp && export MARK=1"),
	  "exec hook: proposed bytes forwarded verbatim");
    CHECK(!strcmp(out, "HOOK-OUT"), "exec hook: hook output reaches caller");

    ash_set_exec_hook(NULL);
    out[0] = '\0';
    rc = ash_run_command("printf FALLBACK", out, sizeof(out), 3);
    CHECK(rc == 0 && strstr(out, "FALLBACK") != NULL,
	  "exec hook: fallback /bin/sh path still works when unset");
}

static void
test_capture_classify_and_bounds(void)
{
    char big[12000];
    char *b;
    int j, trunc = 0;
    size_t k;

    CHECK(ash_capture_classify("tail -f /var/log/syslog") == ASH_CAP_LIVE,
	  "capture: tail -f classified live");
    CHECK(ash_capture_classify("watch date") == ASH_CAP_LIVE,
	  "capture: watch classified live");
    CHECK(ash_capture_classify("journalctl -f") == ASH_CAP_LIVE,
	  "capture: journalctl -f classified live");
    CHECK(ash_capture_classify("dmesg -w") == ASH_CAP_LIVE,
	  "capture: dmesg -w classified live");
    CHECK(ash_capture_classify("docker logs -f ctr") == ASH_CAP_LIVE,
	  "capture: docker logs -f classified live");
    CHECK(ash_capture_classify("make -C src") == ASH_CAP_PLAIN,
	  "capture: make classified plain");
    CHECK(ash_capture_classify("vim foo.c") == ASH_CAP_INTERACTIVE,
	  "capture: vim classified interactive/opaque");

    big[0] = '\0'; k = 0;
    for (j = 0; j < 300 && k + 64 < sizeof(big); j++)
	k += (size_t) snprintf(big + k, sizeof(big) - k,
			       "cc: error at line %d: bad value here\n", j);
    b = ash_capture_bound(big, &trunc);
    CHECK(trunc == 1 && b && strlen(b) <= ASH_CMD_OUTPUT_CAP,
	  "capture: output bounded to ASH_CMD_OUTPUT_CAP");
    CHECK(b && strstr(b, "output truncated") != NULL,
	  "capture: truncation marker present");
    free(b);

    trunc = 0;
    b = ash_capture_bound("password=swordfish in "
			  "/tmp/opencode/ash-wt/no-redactor-long-path/note.md",
			  &trunc);
    CHECK(trunc == 0 && b && strstr(b, "password=swordfish") &&
	  strstr(b, "/tmp/opencode/ash-wt/no-redactor-long-path/note.md") &&
	  !strstr(b, "[REDACTED]"),
	  "capture: real text and long path survive bounding");
    free(b);
}

/* Capture is anonymous RAM: no path on fd 1/2, nested begin/end cannot
 * consume the outer capture, and every path restores the owner's fd. */
static void
test_capture_memfd_and_nesting(void)
{
    char before[512], during[512], after[512], out[256], marker[256];
    ssize_t n;

    n = readlink("/proc/self/fd/1", before, sizeof(before) - 1);
    CHECK(n > 0, "memfd capture: owner fd 1 is resolvable");
    if (n <= 0) return;
    before[n] = '\0';

    CHECK(ash_capture_begin("printf OUTER") == ASH_CAP_PLAIN,
	  "memfd capture: plain command engages capture");
    n = readlink("/proc/self/fd/1", during, sizeof(during) - 1);
    if (n > 0) during[n] = '\0';
    CHECK(n > 0 && strstr(during, "/tmp/") == NULL &&
	  strstr(during, "memfd:") != NULL,
	  "memfd capture: fd 1 is anonymous RAM, no disk path");
    CHECK(ash_capture_active() == 1, "memfd capture: capture is active");
    write(1, "OUTER-BYTES\n", 12);

    CHECK(ash_capture_begin("nvim --clean") == ASH_CAP_INTERACTIVE,
	  "memfd capture: nested TUI begin is classified, not redirected");
    out[0] = marker[0] = '\0';
    CHECK(ash_capture_end(marker, sizeof(marker)) == ASH_CAP_PLAIN &&
	  marker[0] == '\0',
	  "memfd capture: nested end does not consume outer capture");
    n = readlink("/proc/self/fd/1", during, sizeof(during) - 1);
    if (n > 0) during[n] = '\0';
    CHECK(n > 0 && strstr(during, "/tmp/") == NULL,
	  "memfd capture: outer fd stays anonymous after nested end");

    CHECK(ash_capture_end(out, sizeof(out)) == ASH_CAP_PLAIN,
	  "memfd capture: outer end returns plain mode");
    CHECK(strstr(out, "OUTER-BYTES") != NULL,
	  "memfd capture: raw bytes handed back in memory");
    n = readlink("/proc/self/fd/1", after, sizeof(after) - 1);
    if (n > 0) after[n] = '\0';
    CHECK(n > 0 && !strcmp(after, before),
	  "memfd capture: fd 1 restored to the owner after end");
    CHECK(ash_capture_active() == 0, "memfd capture: disengaged after end");

    CHECK(ash_capture_begin("nvim --clean") == ASH_CAP_INTERACTIVE,
	  "memfd capture: TUI begin engages no redirection");
    n = readlink("/proc/self/fd/1", during, sizeof(during) - 1);
    if (n > 0) during[n] = '\0';
    CHECK(n > 0 && !strcmp(during, before),
	  "memfd capture: TUI keeps the owner's fd 1");
    CHECK(ash_capture_end(out, sizeof(out)) == ASH_CAP_INTERACTIVE &&
	  strstr(out, "interactive program") != NULL,
	  "memfd capture: TUI contributes only the opaque marker");

    CHECK(ash_capture_begin("printf RELEASE") == ASH_CAP_PLAIN,
	  "memfd capture: pre-exec release starts a plain capture");
    write(1, "REL-BYTES\n", 10);
    ash_capture_release();
    n = readlink("/proc/self/fd/1", after, sizeof(after) - 1);
    if (n > 0) after[n] = '\0';
    CHECK(n > 0 && !strcmp(after, before),
	  "memfd capture: release restores fd 1 before exec");
    CHECK(ash_capture_active() == 0, "memfd capture: release disengages");
}

/* Replay to the owner must carry every raw byte, not just the first 4x
 * ASH_CMD_OUTPUT_CAP that ash_capture_read() returns to bounded callers. */
static void
test_capture_replay_full(void)
{
    int p[2], saved = dup(1), r, brc;
    size_t total = 40000, n = 0, off = 0;
    char *big, *got, out[ASH_CMD_OUTPUT_BUF];

    if (saved < 0 || pipe(p) < 0) {
	CHECK(0, "capture replay: pipe and saved stdout available");
	return;
    }
    big = (char *) malloc(total + 1);
    got = (char *) malloc(total + 1024);
    if (!big || !got) {
	free(big); free(got);
	close(p[0]); close(p[1]); close(saved);
	CHECK(0, "capture replay: buffers allocated");
	return;
    }
    memset(big, 'R', total);
    big[total] = '\0';
    /* Flush test-harness output before redirecting, or fflush(NULL) in
     * the end hook would sweep those bytes into the capture memfd. */
    fflush(stdout);
    fflush(stderr);
    dup2(p[1], 1);
    close(p[1]);
    brc = ash_capture_begin("printf BIG");
    while (off < total) {
	r = (int) write(1, big + off, total - off);
	if (r <= 0) break;
	off += (size_t) r;
    }
    (void) ash_capture_end(out, sizeof(out));
    dup2(saved, 1);
    close(saved);
    CHECK(brc == ASH_CAP_PLAIN,
	  "capture replay: large plain command engages capture");
    while ((r = (int) read(p[0], got + n, total + 1024 - n)) > 0)
	n += (size_t) r;
    close(p[0]);
    CHECK(n == total,
	  "capture replay: full 40000 bytes reach the owner, no 32768 cap");
    CHECK(n > 32768,
	  "capture replay: output beyond the bounded read cap is not cut");
    CHECK(strlen(out) <= ASH_CMD_OUTPUT_CAP,
	  "capture replay: transcript text still bounded separately");
    free(big); free(got);
}

/* Regression 5: valid role sequences on BOTH wires, command output present. */
static void
test_wire_role_sequences(void)
{
    ash_config_t c;
    ash_msg_t msgs[6];
    char *out, err[256];
    int i, roles, bad, alt;
    memset(msgs, 0, sizeof(msgs));

    memset(&c, 0, sizeof(c));
    snprintf(c.provider, sizeof(c.provider), "openai");
    snprintf(c.base_url, sizeof(c.base_url), "http://stub/v1");
    snprintf(c.model, sizeof(c.model), "stub-model");
    snprintf(c.effort, sizeof(c.effort), "high");
    c.timeout = 30;

    snprintf(msgs[0].role, sizeof(msgs[0].role), "system");
    msgs[0].content = ash_strdup("SYSTEM RULES");
    snprintf(msgs[1].role, sizeof(msgs[1].role), "user");
    msgs[1].content = ash_strdup("guard");
    snprintf(msgs[2].role, sizeof(msgs[2].role), "tool");
    msgs[2].content = ash_strdup("command: make\noutput:\nRED-COMPILER-TEXT");
    snprintf(msgs[3].role, sizeof(msgs[3].role), "user");
    msgs[3].content = ash_strdup("fix it");
    snprintf(msgs[4].role, sizeof(msgs[4].role), "assistant");
    msgs[4].content = ash_strdup("reply: done");
    snprintf(msgs[5].role, sizeof(msgs[5].role), "tool");
    msgs[5].content = ash_strdup("command: make test\noutput:\nPASS");

    ash_http = stub_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":\"ok\"}}]}");

    /* OpenAI: system first, no other system role, output text present. */
    c.wire = ASH_WIRE_OPENAI;
    out = ash_provider_call_messages(&c, msgs, 6, err, sizeof(err));
    free(out);
    CHECK(strstr(stub_body, "RED-COMPILER-TEXT") != NULL &&
	  strstr(stub_body, "PASS") != NULL,
	  "wire openai: command output text present in the array");
    {
	char *r0 = ash_json_get(stub_body, "messages[0].role");
	const char *q = stub_body;
	int nsys = 0;
	while ((q = strstr(q, "\"role\":\"system\"")) != NULL) {
	    nsys++;
	    q += 15;
	}
	CHECK(r0 && !strcmp(r0, "system") && nsys == 1,
	      "wire openai: system is the first element only");
	free(r0);
    }

    /* Anthropic: system lifted out, strictly alternating user/assistant. */
    c.wire = ASH_WIRE_ANTHROPIC;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"content\":[{\"type\":\"text\",\"text\":\"ok\"}]}");
    out = ash_provider_call_messages(&c, msgs, 6, err, sizeof(err));
    free(out);
    CHECK(strstr(stub_body, "\"system\":\"SYSTEM RULES\"") != NULL &&
	  strstr(stub_body, "\"messages\":[") != NULL,
	  "wire anthropic: system lifted to top-level field");
    CHECK(strstr(stub_body, "RED-COMPILER-TEXT") != NULL &&
	  strstr(stub_body, "PASS") != NULL,
	  "wire anthropic: command output text present in the array");
    roles = 0; bad = 0; alt = 1;
    {
	char *prev = NULL;
	for (i = 0; i < 16; i++) {
	    char path[64], *r;
	    snprintf(path, sizeof(path), "messages[%d].role", i);
	    r = ash_json_get(stub_body, path);
	    if (!r)
		break;
	    roles++;
	    if (!strcmp(r, "system"))
		bad = 1;
	    if (prev && !strcmp(prev, r))
		alt = 0;
	    free(prev);
	    prev = r;
	}
	free(prev);
    }
    CHECK(roles >= 2 && !bad && alt,
	  "wire anthropic: valid strictly alternating role sequence");

    for (i = 0; i < 6; i++)
	free(msgs[i].content);
    ash_http = ash_http_libcurl;
}

/* ---- multimodal: attachment input, bounds, wire parts ---- */
static char png_path[600], txt_path[600], big_path[600], dir_path[600], bad_path[600];

static void
make_attachment_files(void)
{
    FILE *f;
    int i;
    snprintf(png_path, sizeof(png_path), "%s/mm.png", TMP);
    snprintf(txt_path, sizeof(txt_path), "%s/mm.txt", TMP);
    snprintf(big_path, sizeof(big_path), "%s/mm-big.png", TMP);
    snprintf(dir_path, sizeof(dir_path), "%s/mm-dir", TMP);
    snprintf(bad_path, sizeof(bad_path), "%s/mm.xyz", TMP);
    f = fopen(png_path, "wb");
    if (f) { fputs("\211PNG\r\n\032\nMM-PIXELS", f); fclose(f); }
    write_file(txt_path, "hello from a text attachment");
    f = fopen(big_path, "wb");
    if (f) {
	for (i = 0; i < ASH_ATTACH_MAX_BYTES / 1024 + 1; i++)
	    fwrite("0123456789ABCDEF", 1, 1024, f);
	fclose(f);
    }
    mkdir(dir_path, 0700);
    write_file(bad_path, "unknown mime");
}

static void
test_attachment_parse_and_bounds(void)
{
    ash_attach_list_t a;
    char err[512], sink[600], *s;
    ash_msg_t m;

    make_attachment_files();
    ash_attach_list_init(&a);
    snprintf(err, sizeof(err), "%s", png_path);
    setenv("ASH_ATTACH", err, 1);
    CHECK(ash_attach_list_load(&a, err, sizeof(err)) == 0,
	  "attach: one image loads");
    CHECK(a.n == 1 && !strcmp(a.items[0].mime, "image/png") &&
	  !strcmp(a.items[0].kind, "image") && a.items[0].bytes == 17 &&
	  a.items[0].b64 && *a.items[0].b64,
	  "attach: mime, kind, decoded bytes and base64 are recorded");
    ash_msg_init(&m);
    m.content = ash_strdup("what is in this picture");
    CHECK(ash_msg_add_attachment(&m, &a.items[0]) == 0 &&
	  m.n_media == 1 && strstr(m.content, "Attached file: ") != NULL,
	  "attach: image becomes an Attached file text part plus a media part");
    CHECK(ash_msg_add_attachment(&m, &a.items[0]) == 0 && m.n_media == 1,
	  "attach: an identical payload is deduplicated");
    ash_transcript_attachment(&a.items[0]);
    snprintf(sink, sizeof(sink), "%s/%s.jsonl",
	     getenv("ASH_TRANSCRIPT_DIR"), "ash-unit");
    s = read_file(sink);
    CHECK(s && strstr(s, "\"kind\":\"attachment\"") &&
	  strstr(s, "\"mime\":\"image/png\"") &&
	  strstr(s, "\"bytes\":17") && strstr(s, "\"name\":\"") &&
	  strstr(s, "\"data\":\""),
	  "attach: sink records kind, mime, bytes, name and bounded base64");
    free(m.content);
    ash_msg_media_free(&m);
    ash_msg_init(&m);

    /* A second image appends to the same payload list, up to the part cap. */
    {
	ash_attach_t b;
	int i;
	memset(&b, 0, sizeof(b));
	snprintf(b.mime, sizeof(b.mime), "image/jpeg");
	snprintf(b.name, sizeof(b.name), "second.jpg");
	snprintf(b.kind, sizeof(b.kind), "image");
	b.b64 = ash_strdup("QUJD");
	b.bytes = 3;
	for (i = 0; i < ASH_MSG_MAX_MEDIA; i++) {
	    snprintf(b.name, sizeof(b.name), "second%d.jpg", i);
	    CHECK(ash_msg_add_attachment(&m, &b) == 0,
		  "attach: multiple media parts append to one message");
	}
	CHECK(m.n_media == ASH_MSG_MAX_MEDIA,
	  "attach: media part count is bounded");
	free(b.b64);
    }
    ash_msg_media_free(&m);
    ash_attach_list_free(&a);

    /* text/plain decodes into the text part; directories get a directory part. */
    ash_attach_list_init(&a);
    snprintf(err, sizeof(err), "%s:%s", txt_path, dir_path);
    setenv("ASH_ATTACH", err, 1);
    CHECK(ash_attach_list_load(&a, err, sizeof(err)) == 0 && a.n == 2,
	  "attach: text file and directory load together");
    CHECK(!strcmp(a.items[0].mime, "text/plain") &&
	  !strcmp(a.items[1].mime, "application/x-directory"),
	  "attach: allowlist maps text and directory MIME types");
    ash_msg_init(&m);
    m.content = ash_strdup("describe these");
    ash_msg_add_attachment(&m, &a.items[0]);
    ash_msg_add_attachment(&m, &a.items[1]);
    CHECK(strstr(m.content, "hello from a text attachment") != NULL &&
	  strstr(m.content, "Attached directory: ") != NULL &&
	  m.n_media == 0,
	  "attach: text and directory stay text parts, no media part");
    free(m.content);
    ash_msg_media_free(&m);
    ash_attach_list_free(&a);

    /* Rejections are clear and do not emit a request. */
    snprintf(err, sizeof(err), "%s", big_path);
    setenv("ASH_ATTACH", err, 1);
    CHECK(ash_attach_list_load(&a, err, sizeof(err)) != 0 &&
	  strstr(err, "too large") && strstr(err, "65536"),
	  "attach: oversize file rejected with the byte cap in the message");
    snprintf(err, sizeof(err), "%s", bad_path);
    setenv("ASH_ATTACH", err, 1);
    CHECK(ash_attach_list_load(&a, err, sizeof(err)) != 0 &&
	  strstr(err, "unsupported"),
	  "attach: unknown extension rejected by the allowlist");
    snprintf(err, sizeof(err), "%s/no-such-file", TMP);
    setenv("ASH_ATTACH", err, 1);
    CHECK(ash_attach_list_load(&a, err, sizeof(err)) != 0 &&
	  strstr(err, "not found"),
	  "attach: missing path rejected clearly");
    unsetenv("ASH_ATTACH");
}

static void
test_multimodal_wire_shapes(void)
{
    ash_config_t c;
    ash_msg_t msgs[2];
    char err[256], *out, body[65536];
    static const char *b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ";

    memset(msgs, 0, sizeof(msgs));
    snprintf(msgs[0].role, sizeof(msgs[0].role), "system");
    msgs[0].content = ash_strdup("SYSTEM RULES");
    snprintf(msgs[1].role, sizeof(msgs[1].role), "user");
    {
	char *t = NULL;
	size_t tl = 0, tc = 0;
	ash_buf_add(&t, &tl, &tc, "what is this");
	msgs[1].content = t;
	snprintf(msgs[1].media[0].mime, sizeof(msgs[1].media[0].mime),
		 "image/png");
	msgs[1].media[0].data = ash_strdup(b64);
	snprintf(msgs[1].media[0].name, sizeof(msgs[1].media[0].name), "x.png");
	msgs[1].n_media = 1;
    }
    memset(&c, 0, sizeof(c));
    snprintf(c.provider, sizeof(c.provider), "openai");
    snprintf(c.base_url, sizeof(c.base_url), "http://stub/v1");
    snprintf(c.model, sizeof(c.model), "stub-model");
    snprintf(c.effort, sizeof(c.effort), "high");
    c.timeout = 30;
    c.wire = ASH_WIRE_OPENAI;
    ash_http = stub_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":\"ok\"}}]}");
    out = ash_provider_call_messages(&c, msgs, 2, err, sizeof(err));
    free(out);
    snprintf(body, sizeof(body), "%s", stub_body);
    CHECK(strstr(body,
		 "\"content\":[{\"type\":\"text\",\"text\":\"what is this\"},"
		 "{\"type\":\"image_url\",\"image_url\":{\"url\":"
		 "\"data:image/png;base64,") != NULL &&
	  strstr(body, b64) != NULL,
	  "wire openai: image is an image_url part with a data: URL");

    /* Text-only body is still a plain string, byte for byte. */
    {
	ash_msg_t plain[2];
	memset(plain, 0, sizeof(plain));
	snprintf(plain[0].role, sizeof(plain[0].role), "system");
	plain[0].content = ash_strdup("SYSTEM RULES");
	snprintf(plain[1].role, sizeof(plain[1].role), "user");
	plain[1].content = ash_strdup("what is this");
	out = ash_provider_call_messages(&c, plain, 2, err, sizeof(err));
	free(out);
	CHECK(strstr(stub_body,
		     "{\"role\":\"user\",\"content\":\"what is this\"}") != NULL &&
	  strstr(stub_body, "\"type\":\"text\"") == NULL &&
	  strstr(stub_body, "image_url") == NULL,
	  "wire openai: text-only message keeps the plain string body");
	free(plain[0].content); free(plain[1].content);
    }

    c.wire = ASH_WIRE_ANTHROPIC;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"content\":[{\"type\":\"text\",\"text\":\"ok\"}]}");
    out = ash_provider_call_messages(&c, msgs, 2, err, sizeof(err));
    free(out);
    CHECK(strstr(stub_body,
		 "\"content\":[{\"type\":\"text\",\"text\":\"what is this\"},"
		 "{\"type\":\"image\",\"source\":{\"type\":\"base64\","
		 "\"media_type\":\"image/png\",\"data\":\"") != NULL &&
	  strstr(stub_body, b64) != NULL,
	  "wire anthropic: image is an image part with a base64 source");
    CHECK(strstr(stub_body, "\"system\":\"SYSTEM RULES\"") != NULL,
	  "wire anthropic: system still lifted out with images present");

    /* Byte-stable prefix across calls, with an image in the first message. */
    {
	char first[65536];
	ash_msg_t more[3];
	snprintf(first, sizeof(first), "%s", stub_body);
	memset(more, 0, sizeof(more));
	more[0] = msgs[0]; more[1] = msgs[1];
	snprintf(more[2].role, sizeof(more[2].role), "assistant");
	more[2].content = ash_strdup("reply: done");
	out = ash_provider_call_messages(&c, more, 3, err, sizeof(err));
	free(out);
	{
	    const char *a = strstr(first, "\"messages\":[");
	    const char *b = strstr(stub_body, "\"messages\":[");
	    size_t plen = a ? strlen(a) : 0;
	    CHECK(a && b && plen > 2 && !strncmp(a, b, plen - 2) &&
		  b[plen - 2] == ',',
		  "wire anthropic: image-bearing prefix is byte-stable across calls");
	}
	free(more[2].content);
    }
    free(msgs[0].content); free(msgs[1].content);
    ash_msg_media_free(&msgs[1]);
    ash_http = ash_http_libcurl;
}

/* ASH_ATTACH must survive from the environment into the real agent loop, not
 * just the helper: one provider request with an image part and one sink row. */
static void
test_agent_attachment_integration(void)
{
    ash_turn_result_t r;
    char err[600], *sink;
    make_attachment_files();
    set_agent_stub_env(1);
    snprintf(err, sizeof(err), "%s", png_path);
    setenv("ASH_ATTACH", err, 1);
    ash_transcript_set_session("ash-unit-mm-agent");
    ash_http = stub_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":"
	     "\"reply: I see a picture\\ndone\"}}]}");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("what is in this picture", NULL, &r);
    CHECK(strstr(stub_body, "\"type\":\"image_url\"") != NULL &&
	  strstr(stub_body, "data:image/png;base64,") != NULL &&
	  strstr(stub_body, "what is in this picture") != NULL,
	  "attach e2e: ASH_ATTACH reaches the provider body as an image part");
    CHECK(strstr(r.reply, "I see a picture") != NULL,
	  "attach e2e: the model answer is unaffected by the extra part");
    snprintf(err, sizeof(err), "%s/%s.jsonl",
	     getenv("ASH_TRANSCRIPT_DIR"), "ash-unit-mm-agent");
    sink = read_file(err);
    CHECK(sink && strstr(sink, "\"kind\":\"attachment\"") &&
	  strstr(sink, "\"mime\":\"image/png\"") &&
	  strstr(sink, "\"bytes\":17"),
	  "attach e2e: the agent loop records a bounded attachment row");
    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
    unsetenv("ASH_ATTACH");
    ash_transcript_set_session("ash-unit");
}

/* ---- provider failure retry: keep the last executed tool, no assistant tail ---- */
static char retry_body1[65536], retry_body2[65536];
static int  retry_calls;

static int
fail_first_http(const char *url, const char *const *headers, const char *body,
		int timeout_s, char **out, char *err, size_t errcap)
{
    if (retry_calls++ == 0) {
	snprintf(err, errcap, "simulated transport reset");
	*out = NULL;
	return -1;
    }
    snprintf(retry_body2, sizeof(retry_body2), "%s", body ? body : "");
    if (retry_calls == 2)
	snprintf(retry_body1, sizeof(retry_body1), "%s", body ? body : "");
    return stub_http(url, headers, body, timeout_s, out, err, errcap);
}

static void
test_provider_retry(void)
{
    ash_turn_result_t r;
    char *sink;
    retry_calls = 0;
    retry_body1[0] = retry_body2[0] = '\0';
    ash_transcript_set_session("ash-unit-retry");
    setenv("ASH_PROVIDER", "openai", 1);
    setenv("ASH_BASE_URL", "https://example.com/v1", 1);
    setenv("ASH_KEY", "TESTKEY", 1);
    setenv("ASH_MODEL", "test-model", 1);
    setenv("ASH_TURNS", "2", 1);
    setenv("ASH_DEBUG", "1", 1);
    unsetenv("ASH_ATTACH");
    ash_http = fail_first_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":"
	     "\"reply: retry worked\\ndone\"}}]}");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("retry me", NULL, &r);
    CHECK(retry_calls == 2, "retry: failed provider call is retried once");
    CHECK(retry_body1[0] && !strcmp(retry_body1, retry_body2),
	  "retry: both calls send the same bytes, ending on the last tool/user element");
    CHECK(strstr(r.reply, "reason=done") != NULL &&
	  strstr(r.reply, "retry worked") != NULL &&
	  strstr(r.reply, "no reply") == NULL,
	  "retry: success after transport failure completes normally");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && strstr(sink, "\"reason\":\"done\"") != NULL,
	  "retry: audit records the successful completion");
    ash_http = ash_http_libcurl;
    ash_transcript_set_session("ash-unit");
    unsetenv("ASH_PROVIDER"); unsetenv("ASH_BASE_URL"); unsetenv("ASH_KEY");
    unsetenv("ASH_MODEL"); unsetenv("ASH_TURNS"); unsetenv("ASH_DEBUG");
}

/* ---- bounded prior context with image elements ---- */
static void
test_bounded_context_with_images(void)
{
    char *b64, *body, tmp[600];
    int i, images = 0, roles = 0;
    const char *p;
    ash_turn_result_t r;
    ash_attach_t a;
    size_t n;

    ash_transcript_set_session("ash-unit-mm-bound");
    /* This case isolates the 48-element / 131072-char prior selector. Turn
     * compaction off so its image budget is the only bound under test. */
    setenv("ASH_COMPACT_CHARS", "0", 1);
    b64 = (char *) malloc(40001);
    CHECK(b64 != NULL, "bounds: base64 buffer allocated");
    if (!b64)
	return;
    memset(b64, 'A', 40000);
    b64[40000] = '\0';
    memset(&a, 0, sizeof(a));
    snprintf(a.kind, sizeof(a.kind), "image");
    snprintf(a.mime, sizeof(a.mime), "image/png");
    a.bytes = 30000;
    a.b64 = b64;
    for (i = 0; i < 60; i++) {
	snprintf(a.name, sizeof(a.name), "image%02d.png", i);
	ash_transcript_attachment(&a);
    }
    setenv("ASH_PROVIDER", "openai", 1);
    setenv("ASH_BASE_URL", "https://example.com/v1", 1);
    setenv("ASH_KEY", "TESTKEY", 1);
    setenv("ASH_MODEL", "test-model", 1);
    setenv("ASH_TURNS", "1", 1);
    unsetenv("ASH_ATTACH");
    ash_http = stub_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":\"reply: done\\ndone\"}}]}");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("how many images are in context", NULL, &r);
    body = ash_strdup(stub_body);
    for (p = body; (p = strstr(p, "\"type\":\"image_url\"")) != NULL; p += 8)
	images++;
    for (p = body; (p = strstr(p, "\"role\":")) != NULL; p += 7)
	roles++;
    /* Each element is ~40 KB, so only three fit under 131072 chars. The
     * newest images survive; the older 57 are dropped before any text. */
    CHECK(images == 3,
	  "bounds: 60 image elements trimmed to the 131072-char budget (3 kept)");
    CHECK(roles <= 48 + 3 + 2,
	  "bounds: prior element count stays inside the 48 element window");
    n = strlen(body);
    CHECK(n < 2 * 131072 + 40000,
	  "bounds: serialized request cannot overflow with images present");
    CHECK(strstr(body, "image57.png") != NULL &&
	  strstr(body, "image00.png") == NULL,
	  "bounds: newest images survive, oldest image elements are dropped first");
    free(body);
    ash_http = ash_http_libcurl;
    ash_transcript_set_session("ash-unit");
    snprintf(tmp, sizeof(tmp), "%s/ash-unit-mm-bound/transcript.jsonl",
	     getenv("ASH_SESSIONS_DIR"));
    unlink(tmp);
    snprintf(tmp, sizeof(tmp), "%s/ash-unit-mm-bound.jsonl",
	     getenv("ASH_TRANSCRIPT_DIR"));
    unlink(tmp);
    free(b64);
    unsetenv("ASH_PROVIDER"); unsetenv("ASH_BASE_URL"); unsetenv("ASH_KEY");
    unsetenv("ASH_MODEL"); unsetenv("ASH_TURNS");
    unsetenv("ASH_COMPACT_CHARS");
}

/* ---- foreground command execution, no background jobs ---- */
static char *
sink_line_with(const char *text, const char *needle)
{
    const char *p, *start, *end;
    if (!text || !(p = strstr(text, needle)))
	return NULL;
    start = p;
    while (start > text && start[-1] != '\n')
	start--;
    end = strchr(p, '\n');
    if (!end)
	end = p + strlen(p);
    return ash_strndup(start, (size_t) (end - start));
}

/* A long command runs in the foreground until it finishes. There is no shell
 * id, output file, background event or reason=backgrounded. */
static void
test_foreground_long_command(void)
{
    ash_turn_result_t r;
    char *sink;
    long long t0, elapsed;

    set_agent_stub_env(2);
    setenv("ASH_DEBUG", "1", 1);
    unsetenv("ASH_ATTACH");
    ash_transcript_set_session("ash-unit-foreground");
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "reply: running a long command\n"
	     "propose: sleep 1; echo FG-LONG-MARK\n"
	     "done");
    snprintf(capture_replies[1], sizeof(capture_replies[1]),
	     "reply: finished with FG-LONG-MARK\ndone");
    capture_reply_n = 2;
    capture_n = 0;
    ash_http = capture_http;
    t0 = ash_now_ms();
    memset(&r, 0, sizeof(r));
    ash_agent_turn("run a long command", NULL, &r);
    elapsed = ash_now_ms() - t0;

    CHECK(capture_n == 2, "fg: a tool turn still gets a final-reply pass");
    CHECK(elapsed >= 900, "fg: the turn waits for the foreground command");
    CHECK(strstr(r.reply, "FG-LONG-MARK") != NULL,
	  "fg: the real command output reaches the displayed reply");
    CHECK(strstr(r.reply, "reason=backgrounded") == NULL &&
	  strstr(r.reply, "shell id") == NULL &&
	  strstr(r.reply, "background") == NULL,
	  "fg: no background reason or notice is shown");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && strstr(sink, "\"kind\":\"background_pending\"") == NULL &&
	  strstr(sink, "\"kind\":\"background_complete\"") == NULL &&
	  strstr(sink, "\"shell_id\"") == NULL,
	  "fg: no background or shell id event is audited");
    CHECK(sink && strstr(sink, "FG-LONG-MARK") != NULL,
	  "fg: real foreground output is audited in agent_exec");
    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
    unsetenv("ASH_DEBUG");
    ash_transcript_set_session("ash-unit");
}

static int
count_str(const char *hay, const char *needle)
{
    int n = 0;
    const char *p = hay;
    size_t m = strlen(needle);
    if (!m || !hay)
	return 0;
    while ((p = strstr(p, needle)) != NULL) {
	n++;
	p += m;
    }
    return n;
}

/* ---- streaming: blocks reach the pane at their turn boundary ----------
 * The callback records each finished block and the provider-call number at
 * which it arrived. A command emitted at call 1 is on the pane before call 2
 * and before that call's tool runs: no end-of-turn dump. */
static char  stream_log[65536];
static char *stream_arr[64];
static int   stream_at_call[64];
static int   stream_blocks = 0;

static void
stream_cb(const char *block, void *ctx)
{
    (void) ctx;
    if (!block || !*block)
	return;
    if (stream_blocks < 64) {
	stream_arr[stream_blocks] = ash_strdup(block);
	stream_at_call[stream_blocks] = scripted_calls;
	stream_blocks++;
    }
    if (strlen(stream_log) + strlen(block) + 2 < sizeof(stream_log)) {
	strcat(stream_log, block);
	strcat(stream_log, "\n");
    }
}

static void
stream_reset(void)
{
    int i;
    stream_log[0] = '\0';
    stream_blocks = 0;
    scripted_calls = 0;
    for (i = 0; i < 64; i++) {
	free(stream_arr[i]);
	stream_arr[i] = NULL;
	stream_at_call[i] = 0;
    }
}

static int
stream_find(const char *needle)
{
    int i;
    for (i = 0; i < stream_blocks; i++)
	if (stream_arr[i] && strstr(stream_arr[i], needle))
	    return i;
    return -1;
}

static void
test_streaming_order(void)
{
    ash_turn_result_t r;
    char composed[65536];
    int one, two, first, final;

    set_agent_stub_env(4);
    setenv("ASH_DEBUG", "0", 1);
    ash_http = scripted_http;
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: STREAM-FIRST-ANSWER\n"
	     "propose: echo STREAM-CMD-ONE\ndone");
    snprintf(scripted[1], sizeof(scripted[1]),
	     "propose: echo STREAM-CMD-TWO\n"
	     "reply: STREAM-MID-ANSWER\ndone");
    snprintf(scripted[2], sizeof(scripted[2]),
	     "reply: STREAM-FINAL-ANSWER\ndone");
    scripted_n = 3; scripted_i = 0;
    stream_reset();
    memset(&r, 0, sizeof(r));
    ash_agent_turn_stream("stream two steps", NULL, &r, stream_cb, NULL);

    one = stream_find("STREAM-CMD-ONE");
    two = stream_find("STREAM-CMD-TWO");
    first = stream_find("STREAM-FIRST-ANSWER");
    final = stream_find("STREAM-FINAL-ANSWER");
    CHECK(one >= 0 && stream_at_call[one] == 1,
	  "stream: first command line is on the pane before the next provider call");
    CHECK(two >= 0 && stream_at_call[two] == 2,
	  "stream: second command line follows the second provider call");
    CHECK(one >= 0 && two > one && final > two && first >= 0 && first < one,
	  "stream: command and reply blocks arrive in turn order");
    CHECK(count_str(stream_log, "STREAM-CMD-ONE") == 1 &&
	  count_str(stream_log, "STREAM-CMD-TWO") == 1 &&
	  count_str(stream_log, "STREAM-FIRST-ANSWER") == 1 &&
	  count_str(stream_log, "STREAM-MID-ANSWER") == 1 &&
	  count_str(stream_log, "STREAM-FINAL-ANSWER") == 1,
	  "stream: no command or reply is duplicated on the pane");
    snprintf(composed, sizeof(composed), "%s\n", r.reply);
    CHECK(!strcmp(composed, stream_log),
	  "stream: pane bytes match the composed ASH_REPLY block exactly");

    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
    unsetenv("ASH_DEBUG");
    stream_reset();
}

static void
test_streaming_no_duplicates(void)
{
    ash_turn_result_t r;

    set_agent_stub_env(3);
    setenv("ASH_DEBUG", "0", 1);
    ash_http = scripted_http;

    /* An unchanged final is the reply already streamed in turn 1. */
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: STREAM-ONCE-ONLY\ndone");
    scripted_n = 1; scripted_i = 0;
    stream_reset();
    memset(&r, 0, sizeof(r));
    ash_agent_turn_stream("stream unchanged final", NULL, &r, stream_cb, NULL);
    CHECK(count_str(stream_log, "STREAM-ONCE-ONLY") == 1,
	  "stream: an unchanged final answer is shown exactly once");

    /* A narration streak shares one display slot: only its final text is
     * streamed, and only once. All three stay in the transcript. */
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: STREAK-A\nreply: STREAK-B\nreply: STREAK-C\ndone");
    scripted_n = 1; scripted_i = 0;
    stream_reset();
    memset(&r, 0, sizeof(r));
    ash_agent_turn_stream("stream reply streak", NULL, &r, stream_cb, NULL);
    CHECK(count_str(stream_log, "STREAK-") == 1 &&
	  strstr(stream_log, "STREAK-C") != NULL &&
	  !strstr(stream_log, "STREAK-A") && !strstr(stream_log, "STREAK-B"),
	  "stream: a one-turn reply streak streams only its final text once");

    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
    unsetenv("ASH_DEBUG");
    stream_reset();
}

static void
test_streaming_debug(void)
{
    ash_turn_result_t r;
    char composed[65536];

    set_agent_stub_env(3);
    setenv("ASH_DEBUG", "1", 1);
    ash_http = scripted_http;
    snprintf(scripted[0], sizeof(scripted[0]),
	     "propose: echo STREAM-DEBUG-OUT\n"
	     "reply: STREAM-DEBUG-OK\ndone");
    snprintf(scripted[1], sizeof(scripted[1]),
	     "reply: STREAM-DEBUG-FINAL\ndone");
    scripted_n = 2; scripted_i = 0;
    stream_reset();
    memset(&r, 0, sizeof(r));
    ash_agent_turn_stream("stream debug", NULL, &r, stream_cb, NULL);
    CHECK(strstr(stream_log, "ash: executed") &&
	  strstr(stream_log, "exit: 0") &&
	  strstr(stream_log, "STREAM-DEBUG-OUT") &&
	  strstr(stream_log, "[ash debug]"),
	  "stream: debug mode streams command detail, output and audit footer");
    CHECK(count_str(stream_log, "\nSTREAM-DEBUG-OUT\n") == 1 &&
	  count_str(stream_log, "STREAM-DEBUG-OK") == 1,
	  "stream: debug command output and reply each appear once");
    snprintf(composed, sizeof(composed), "%s\n", r.reply);
    CHECK(!strcmp(composed, stream_log),
	  "stream: debug pane bytes match the composed ASH_REPLY block");

    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
    unsetenv("ASH_DEBUG");
    stream_reset();
}

/* ---- mandatory final reply after a tool call ---- */
static void
test_final_pass(void)
{
    ash_turn_result_t r;
    char *sink, *line, mark[64];
    const char *a, *b, *end, *prev;
    size_t plen;
    int i, ok;

    /* 1 and 2. A reply that runs a tool and says done is not the end. It
     * forces exactly one more provider call, which gives the final reply
     * with done and no tool and stops at two calls, even with ASH_TURNS=1. */
    ash_transcript_set_session("ash-unit-finalpass-two");
    set_agent_stub_env(1);
    setenv("ASH_DEBUG", "1", 1);   /* reason strings are a debug display line */
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "reply: looking for the skill\n"
	     "propose: echo FP-TOOL-MARK\n"
	     "done");
    snprintf(capture_replies[1], sizeof(capture_replies[1]),
	     "reply: the color report is blue\ndone");
    capture_reply_n = 2; capture_n = 0;
    ash_http = capture_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("find the color report", NULL, &r);
    CHECK(capture_n == 2,
	  "final-pass: tool call plus done triggers a second provider call");
    CHECK(strstr(r.reply, "the color report is blue") != NULL,
	  "final-pass: the extra turn supplies the final reply");
    CHECK(strstr(r.reply, "reason=done") != NULL,
	  "final-pass: final reply with done and no tool stops normally");
    CHECK(capture_bodies[1] && strstr(capture_bodies[1],
	  "The previous turn ran commands. You must now give the final reply "
	  "with no further tools.") != NULL,
	  "final-pass: a USER note is appended before the next provider call");
    CHECK(capture_bodies[1] &&
	  strstr(capture_bodies[1], "command: echo FP-TOOL-MARK") != NULL,
	  "final-pass: the executed tool stays in the ordered messages array");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && strstr(sink, "\"kind\":\"final_pass_required\"") != NULL &&
	  strstr(sink, "\"turn\":1") != NULL &&
	  strstr(sink, "\"granted\":true") != NULL,
	  "final-pass: final_pass_required is audited with the turn number");
    line = sink ? sink_line_with(sink, "\"kind\":\"agent_done\"") : NULL;
    CHECK(line && strstr(line, "\"reason\":\"done\"") != NULL,
	  "final-pass: agent_done keeps reason done after the final reply");
    free(line);

    /* 3 and 7. Two tool turns each force their own final pass, and every
     * earlier messages element stays byte-identical as notes append. */
    ash_transcript_set_session("ash-unit-finalpass-chain");
    for (i = 1; i <= 2; i++) {
	snprintf(mark, sizeof(mark), "FP-CHAIN-MARK-%d", i);
	snprintf(capture_replies[i - 1], sizeof(capture_replies[0]),
		 "reply: step %d\npropose: echo %s\ndone", i, mark);
    }
    snprintf(capture_replies[2], sizeof(capture_replies[0]),
	     "reply: both steps are done\ndone");
    capture_reply_n = 3; capture_n = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("run two steps and report", NULL, &r);
    CHECK(capture_n == 3,
	  "final-pass: each tool turn forces its own final-reply pass");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && count_str(sink, "\"kind\":\"final_pass_required\"") == 2,
	  "final-pass: two forced passes are audited in a chain");
    CHECK(sink && strstr(sink, "\"turn\":2") != NULL,
	  "final-pass: the second event carries its turn number");
    CHECK(strstr(r.reply, "both steps are done") != NULL &&
	  strstr(r.reply, "FP-CHAIN-MARK-1") != NULL &&
	  strstr(r.reply, "FP-CHAIN-MARK-2") != NULL,
	  "final-pass: both commands and the final reply are displayed");
    ok = 1;
    for (i = 0; i < capture_n - 1; i++) {
	a = strstr(capture_bodies[i], "\"messages\":[");
	b = strstr(capture_bodies[i + 1], "\"messages\":[");
	end = a ? strstr(a, "],\"reasoning_effort\"") : NULL;
	plen = (a && end) ? (size_t) (end - a) : 0;
	if (!plen || !b || strncmp(a, b, plen) || b[plen] != ',')
	    ok = 0;
    }
    CHECK(ok, "final-pass: earlier messages stay byte-identical as notes append");

    /* 4. A done with no tool call still stops after one call, with no
     * forced pass event. */
    ash_transcript_set_session("ash-unit-finalpass-one");
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "reply: only an answer\ndone");
    capture_reply_n = 1; capture_n = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("no tools needed", NULL, &r);
    CHECK(capture_n == 1,
	  "final-pass: done without a tool call stops after one provider call");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && strstr(sink, "\"kind\":\"final_pass_required\"") == NULL,
	  "final-pass: no forced pass when no tool ran");

    /* 5. The cap stops a model that runs a tool and emits done on every
     * turn. The pass that cannot be granted is audited as well. */
    ash_transcript_set_session("ash-unit-finalpass-cap");
    set_agent_stub_env(0);
    setenv("ASH_DEBUG", "1", 1);
    for (i = 0; i <= ASH_FINAL_PASS_MAX; i++) {
	snprintf(mark, sizeof(mark), "FP-CAP-MARK-%d", i + 1);
	snprintf(capture_replies[i], sizeof(capture_replies[0]),
		 "reply: step %d\npropose: echo %s\ndone", i + 1, mark);
    }
    capture_reply_n = ASH_FINAL_PASS_MAX + 1; capture_n = 0;
    ash_http = capture_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("keep working and report", NULL, &r);
    CHECK(capture_n == ASH_FINAL_PASS_MAX + 1,
	  "final-pass: cap stops after eight forced passes and one denied turn");
    CHECK(strstr(r.reply, "reason=final-pass-limit") != NULL,
	  "final-pass: stop reason is final-pass-limit at the cap");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && count_str(sink, "\"kind\":\"final_pass_required\"") ==
	  ASH_FINAL_PASS_MAX + 1,
	  "final-pass: all forced pass events are audited at the cap");
    CHECK(sink && strstr(sink, "\"granted\":false") != NULL,
	  "final-pass: the denied event is audited with granted false");
    line = sink ? sink_line_with(sink, "\"kind\":\"agent_done\"") : NULL;
    CHECK(line && strstr(line, "\"reason\":\"final-pass-limit\"") != NULL,
	  "final-pass: agent_done records the cap reason");
    free(line);

    /* 6. An early done after an exploratory read is not the end of the task.
     * A done with no final reply after a tool call forces another pass, even
     * with ASH_TURNS=1, until the model states the verified result. */
    ash_transcript_set_session("ash-unit-finalpass-early-done");
    set_agent_stub_env(1);
    setenv("ASH_DEBUG", "1", 1);
    unsetenv("ASH_ATTACH");
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "reply: reading the brief\n"
	     "propose: echo FP-EARLY-MARK\n"
	     "done");
    snprintf(capture_replies[1], sizeof(capture_replies[1]), "done");
    snprintf(capture_replies[2], sizeof(capture_replies[2]),
	     "reply: verified FP-EARLY-MARK\ndone");
    capture_reply_n = 3; capture_n = 0;
    ash_http = capture_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("read and finish", NULL, &r);
    CHECK(capture_n == 3,
	  "final-pass: early done after a read forces a final reply");
    CHECK(strstr(r.reply, "verified FP-EARLY-MARK") != NULL,
	  "final-pass: the final verified reply is displayed");
    CHECK(strstr(r.reply, "reason=done") != NULL,
	  "final-pass: the loop stops only after the final reply");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && count_str(sink, "\"kind\":\"final_pass_required\"") == 2,
	  "final-pass: two forced passes are audited for the early done");
    CHECK(sink && strstr(sink, "reason=backgrounded") == NULL,
	  "final-pass: no background reason is used for an early done");
    unsetenv("ASH_DEBUG");
    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
    ash_transcript_set_session("ash-unit");
}

/* ---- intermediate replies: each accepted reply is shown in turn order ---- */
static void
test_intermediate_replies(void)
{
    ash_turn_result_t r;
    const char *a, *b, *c;
    char *sys1, *sys2;

    set_agent_stub_env(4);
    setenv("ASH_DEBUG", "0", 1);
    ash_http = scripted_http;

    /* Two replies in two turns both appear, in the order the model gave
     * them. The command from turn 1 stays between them. */
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: IR-FIRST-ANSWER\n"
	     "propose: echo IR-FIRST-CMD");
    snprintf(scripted[1], sizeof(scripted[1]),
	     "reply: IR-SECOND-ANSWER\n"
	     "done");
    scripted_n = 2; scripted_i = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("two replies", NULL, &r);
    a = strstr(r.reply, "IR-FIRST-ANSWER");
    b = strstr(r.reply, "IR-SECOND-ANSWER");
    c = strstr(r.reply, "IR-FIRST-CMD");
    CHECK(a && b && a < b,
	  "intermediate: two replies in two turns both appear in turn order");
    CHECK(a && b && c && a < c && c < b,
	  "intermediate: the turn 1 command stays between the two replies");

    /* A reply, then a command in a later turn, then a different final
     * reply: all three appear in chronological order. */
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: IR-EARLY-MARK");
    snprintf(scripted[1], sizeof(scripted[1]),
	     "propose: echo IR-MID-CMD\n"
	     "reply: IR-LATE-MARK\n"
	     "done");
    scripted_n = 2; scripted_i = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("reply then command then reply", NULL, &r);
    a = strstr(r.reply, "IR-EARLY-MARK");
    b = strstr(r.reply, "IR-MID-CMD");
    c = strstr(r.reply, "IR-LATE-MARK");
    CHECK(a && b && c && a < b && b < c,
	  "intermediate: reply, later command, different final reply in order");

    /* An unchanged final is not shown a second time. */
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: IR-ONCE-ONLY\ndone");
    scripted_n = 1; scripted_i = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("unchanged final", NULL, &r);
    CHECK(count_str(r.reply, "IR-ONCE-ONLY") == 1,
	  "intermediate: an unchanged final reply is not duplicated");

    /* An unrelated final instruction does not erase the earlier answer. */
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: IR-VALUE-IS-42\n"
	     "propose: echo IR-VALUE-IS-42");
    snprintf(scripted[1], sizeof(scripted[1]),
	     "reply: Use commas, semicolons, colons or plain sentences.\n"
	     "done");
    scripted_n = 2; scripted_i = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("answer then unrelated instruction", NULL, &r);
    a = strstr(r.reply, "IR-VALUE-IS-42");
    b = strstr(r.reply, "Use commas, semicolons, colons or plain sentences.");
    CHECK(a && b && a < b,
	  "intermediate: an unrelated final instruction preserves the earlier answer");

    /* ASH_NO_INSTRUCTIONS keeps the exact old system element and wire
     * body when a run emits no reply action at all. */
    setenv("ASH_NO_INSTRUCTIONS", "1", 1);
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose: echo IR-NOREPLY-ONE");
    snprintf(capture_replies[1], sizeof(capture_replies[1]),
	     "propose: echo IR-NOREPLY-TWO\ndone");
    snprintf(capture_replies[2], sizeof(capture_replies[2]),
	     "reply: IR-NOREPLY-FINAL\ndone");
    capture_reply_n = 3; capture_n = 0;
    ash_http = capture_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("no reply byte stability", NULL, &r);
    CHECK(capture_n == 3,
	  "intermediate: no-reply tool turn plus its final-reply call");
    sys1 = ash_json_get(capture_bodies[0], "messages[0].content");
    sys2 = ash_json_get(capture_bodies[1], "messages[0].content");
    CHECK(sys1 && sys2 && !strcmp(sys1, sys2) &&
	  strstr(sys1, "You are ash, the agent inside the owner's zsh.") == sys1 &&
	  !strstr(sys1, "Instructions from:"),
	  "intermediate: ASH_NO_INSTRUCTIONS system element stays exact with no reply");
    {
	const char *x = strstr(capture_bodies[0], "\"messages\":[");
	const char *y = strstr(capture_bodies[1], "\"messages\":[");
	const char *end = x ? strstr(x, "],\"reasoning_effort\"") : NULL;
	size_t plen = (x && end) ? (size_t) (end - x) : 0;
	CHECK(plen > 0 && y && !strncmp(x, y, plen) && y[plen] == ',',
	      "intermediate: ASH_NO_INSTRUCTIONS body prefix byte-stable with no reply");
    }
    free(sys1); free(sys2);
    unsetenv("ASH_NO_INSTRUCTIONS");

    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
    unsetenv("ASH_DEBUG");
}

/* ---- reply display hygiene: leaked tags stay in the sink, not the pane ---- */
static void
test_reply_display_cleanup(void)
{
    ash_turn_result_t r;
    ash_disp_event_t ev[1];
    char *b, *sink, *row;
    int i;

    ash_transcript_set_session("ash-unit-reply-clean");
    set_agent_stub_env(3);
    setenv("ASH_DEBUG", "0", 1);

    /* The real leak: a closing tag and a trailing propose tag appended to
     * the answer inside one reply line. The pane shows the prose only. A
     * second turn proves the raw text is still in the provider array. */
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "reply: The answer is 42. </think>propose: true");
    snprintf(capture_replies[1], sizeof(capture_replies[1]), "done");
    capture_reply_n = 2; capture_n = 0;
    ash_http = capture_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("reply with a trailing leaked tag", NULL, &r);
    CHECK(strstr(r.reply, "The answer is 42.") &&
	  !strstr(r.reply, "propose:") && !strstr(r.reply, "think"),
	  "reply-clean: a reply ending with a leaked propose tag shows only the answer");

    sink = read_file(ash_transcript_sink_path());
    row = sink_line_with(sink, "agent_reply");
    CHECK(row && strstr(row, "propose: true") && strstr(row, "think"),
	  "reply-clean: agent_reply transcript row keeps the raw leaked text");
    free(row);
    CHECK(capture_n == 2 && capture_bodies[1] &&
	  strstr(capture_bodies[1], "propose: true") &&
	  strstr(capture_bodies[1], "think"),
	  "reply-clean: the messages array keeps the raw reply text");
    CHECK(!strstr(sink, "\"command\":\"true\""),
	  "reply-clean: no command true was executed from the leaked tag");

    /* The remaining cases are one turn each. */
    setenv("ASH_TURNS", "1", 1);
    ash_http = stub_http;

    /* A closing tag with a harness id is cleaned on its own. */
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":"
	     "\"reply: All done </parameter:6124c78e>\\ndone\"}}]}");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("reply with a harness id tag", NULL, &r);
    CHECK(strstr(r.reply, "All done") && !strstr(r.reply, "parameter") &&
	  !strstr(r.reply, "</"),
	  "reply-clean: a closing tag with a harness id is removed from display");

    /* A bare boolean tag with no closing tag is cleaned too. */
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":"
	     "\"reply: Answer ready propose: true\\ndone\"}}]}");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("reply with a bare trailing tag", NULL, &r);
    CHECK(strstr(r.reply, "Answer ready") && !strstr(r.reply, "propose:"),
	  "reply-clean: a bare trailing propose tag is removed from display");

    /* Prose that merely mentions propose must survive unchanged. */
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":"
	     "\"reply: You can propose: a change when ready\\ndone\"}}]}");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("reply that mentions propose in prose", NULL, &r);
    CHECK(strstr(r.reply, "You can propose: a change when ready"),
	  "reply-clean: propose in ordinary prose is not altered");

    /* Whole-line leaked protocol markup is dropped, answer order kept. */
    memset(ev, 0, sizeof(ev));
    snprintf(ev[0].kind, sizeof(ev[0].kind), "reply");
    snprintf(ev[0].reply, sizeof(ev[0].reply),
	     "First line\npropose: true\nstate: x\nreply: y\ndone\nLast line");
    b = ash_display_compose(ev, 1, 0, 1, "done", 1, 0, 0, 0, 0);
    CHECK(b && strstr(b, "First line") && strstr(b, "Last line") &&
	  strstr(b, "First line") < strstr(b, "Last line") &&
	  !strstr(b, "propose:") && !strstr(b, "state:") &&
	  !strstr(b, "reply:") && !strstr(b, "\ndone"),
	  "reply-clean: lines beginning with protocol tags are dropped in order");
    free(b);

    /* An answer made only of leaked markup yields no display event. */
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":"
	     "\"reply: propose: true\\ndone\"}}]}");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("empty after cleanup", NULL, &r);
    CHECK(!*r.reply && !strstr(r.reply, "propose:"),
	  "reply-clean: an empty reply after cleanup emits no display event");

    /* Intermediate replies with real content are still shown, cleaned. */
    setenv("ASH_TURNS", "3", 1);
    ash_http = scripted_http;
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: First real answer propose: true");
    snprintf(scripted[1], sizeof(scripted[1]),
	     "reply: Second real answer\ndone");
    scripted_n = 2; scripted_i = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("intermediate replies with leaks", NULL, &r);
    CHECK(strstr(r.reply, "First real answer") &&
	  strstr(r.reply, "Second real answer") &&
	  strstr(r.reply, "First real answer") < strstr(r.reply, "Second real answer") &&
	  !strstr(r.reply, "propose:"),
	  "reply-clean: intermediate replies with real content are still shown");

    /* A narration streak in one turn uses a single display slot, updated to
     * the last reply in that turn. All replies stay in the transcript. */
    ash_transcript_set_session("ash-unit-reply-streak");
    snprintf(scripted[0], sizeof(scripted[0]),
	     "reply: NARR-ONE-A\n"
	     "reply: NARR-ONE-B\n"
	     "reply: NARR-ONE-C\ndone");
    scripted_n = 1; scripted_i = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("one narration turn", NULL, &r);
    CHECK(count_str(r.reply, "NARR-ONE-") == 1 &&
	  strstr(r.reply, "NARR-ONE-C") != NULL,
	  "narration: a streak of replies in one turn shows only the last one");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && count_str(sink, "\"kind\":\"agent_reply\"") == 3,
	  "narration: every reply is still audited in the transcript");

    /* Across many turns the pane stays bounded, but the final answer is
     * always shown even when it arrives after the visible cap. */
    setenv("ASH_TURNS", "10", 1);
    for (i = 0; i < 10; i++)
	snprintf(scripted[i], sizeof(scripted[i]), "reply: NARR-MARK-%d%s",
		 i, i == 9 ? "\ndone" : "");
    scripted_n = 10; scripted_i = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("many narration turns", NULL, &r);
    CHECK(count_str(r.reply, "NARR-MARK-") <= 9 &&
	  strstr(r.reply, "NARR-MARK-9") != NULL,
	  "narration: displayed replies stay bounded and the final one is shown");
    unsetenv("ASH_TURNS");

    ash_transcript_set_session("ash-unit-reply-clean");
    ash_http = ash_http_libcurl;
    unsetenv("ASH_DEBUG");
    clear_agent_stub_env();
    ash_transcript_set_session("ash-unit");
}

/* ---- model text hygiene, grounded corrective pass, reply collapse ---- */
static void
test_text_hygiene_and_grounding(void)
{
    ash_turn_result_t r;
    char *sink, *row, *cmd, path[600];
    int i;

    /* 1. Harness closing tags and protocol-like fragments are stripped
     * from reply and action bodies before display. The propose command,
     * including a heredoc body that mentions tags, stays byte-exact. */
    ash_transcript_set_session("ash-unit-hygiene-tags");
    set_agent_stub_env(1);
    setenv("ASH_DEBUG", "0", 1);
    snprintf(path, sizeof(path), "%s/hyg-heredoc.txt", TMP);
    unlink(path);
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "state: step 1 </think> reply: not-a-real-reply\n"
	     "reply: HYG-ANSWER </think>propose: true\n"
	     "propose: cat > %s <<'HD'\n"
	     "</think> in heredoc\n"
	     "reply: in heredoc\n"
	     "HD\n"
	     "done", path);
    snprintf(capture_replies[1], sizeof(capture_replies[1]),
	     "reply: HYG-DONE\ndone");
    capture_reply_n = 2; capture_n = 0;
    ash_http = capture_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("hygiene", NULL, &r);
    CHECK(strstr(r.reply, "HYG-ANSWER") &&
	  !strstr(r.reply, "think") && !strstr(r.reply, "propose:"),
	  "hygiene: reply and state leaks are absent from the pane");
    sink = read_file(ash_transcript_sink_path());
    row = sink ? sink_line_with(sink, "\"kind\":\"agent_action\"") : NULL;
    CHECK(row && strstr(row, "step 1") && !strstr(row, "think") &&
	  !strstr(row, "not-a-real-reply"),
	  "hygiene: agent_action body is cleaned before display");
    free(row);
    row = sink ? sink_line_with(sink, "\"kind\":\"agent_reply\"") : NULL;
    CHECK(row && strstr(row, "think") && strstr(row, "propose: true"),
	  "hygiene: raw agent_reply audit row and messages are unchanged");
    free(row);
    CHECK(capture_n == 2 && capture_bodies[1] &&
	  strstr(capture_bodies[1], "propose: true") &&
	  strstr(capture_bodies[1], "think"),
	  "hygiene: provider array keeps the raw reply bytes");
    cmd = exec_command_field(sink, "</think> in heredoc");
    CHECK(cmd && strstr(cmd, "reply: in heredoc") &&
	  strstr(cmd, "</think> in heredoc"),
	  "hygiene: byte-exact heredoc and tag-like body lines still execute");
    free(cmd);
    {
	char *got = read_file(path);
	CHECK(got && strstr(got, "reply: in heredoc"),
	      "hygiene: heredoc content reached the file unchanged");
    }

    /* 2. A stock no-command line is not final. One bounded USER note
     * forces a pass that runs a command and states the real result. */
    ash_transcript_set_session("ash-unit-grounding-pass");
    set_agent_stub_env(2);
    setenv("ASH_DEBUG", "1", 1);
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "reply: Understood, no command ran this turn.\ndone");
    snprintf(capture_replies[1], sizeof(capture_replies[1]),
	     "reply: checking swap\n"
	     "propose: printf 'Swap: total 39Gi used 48Mi free 39Gi\\n'\n"
	     "done");
    snprintf(capture_replies[2], sizeof(capture_replies[2]),
	     "reply: Swap: total 39Gi, used 48Mi, free 39Gi.\ndone");
    capture_reply_n = 3; capture_n = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("how much swap?", NULL, &r);
    CHECK(capture_n == 3,
	  "grounding: a stock non-answer extends the bound by one pass");
    CHECK(capture_bodies[1] && strstr(capture_bodies[1],
	  "No command ran in the previous turn. Run a command and give a "
	  "reply grounded in its output."),
	  "grounding: a USER note asks for a grounded answer");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && count_str(sink, "\"kind\":\"grounding_pass_required\"") == 1 &&
	  strstr(sink, "\"turn\":1") && strstr(sink, "\"granted\":true"),
	  "grounding: the corrective pass is audited with turn and grant");
    row = sink ? sink_line_with(sink, "\"kind\":\"agent_exec\"") : NULL;
    CHECK(row && strstr(row, "printf 'Swap: total 39Gi"),
	  "grounding: the corrective pass ran a real command");
    free(row);
    CHECK(strstr(r.reply, "39Gi") && strstr(r.reply, "48Mi") &&
	  strstr(r.reply, "Swap: total") &&
	  !strstr(r.reply, "no command ran") &&
	  !strstr(r.reply, "ready for the next request") &&
	  strstr(r.reply, "reason=done"),
	  "grounding: final answer carries real values and no stock line");
    row = sink ? sink_line_with(sink, "\"kind\":\"agent_done\"") : NULL;
    CHECK(row && strstr(row, "\"reason\":\"done\""),
	  "grounding: the loop stops on a real done after the grounded reply");
    free(row);

    /* 3. The corrective pass has a hard cap: a model that repeats the
     * stock line stops with its own reason, not duplicate-stall. */
    ash_transcript_set_session("ash-unit-grounding-cap");
    set_agent_stub_env(0);
    setenv("ASH_DEBUG", "1", 1);
    for (i = 0; i <= ASH_GROUNDING_PASS_MAX; i++)
	snprintf(capture_replies[i], sizeof(capture_replies[0]),
		 "reply: Understood, no command ran this turn.\ndone");
    capture_reply_n = ASH_GROUNDING_PASS_MAX + 1; capture_n = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("how much swap?", NULL, &r);
    CHECK(capture_n == ASH_GROUNDING_PASS_MAX + 1,
	  "grounding: cap stops after the bounded number of passes");
    CHECK(strstr(r.reply, "reason=grounding-pass-limit") != NULL &&
	  !strstr(r.reply, "no command ran"),
	  "grounding: cap reason is shown and no stock line reaches the pane");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && count_str(sink, "\"kind\":\"grounding_pass_required\"") ==
	  ASH_GROUNDING_PASS_MAX + 1 && strstr(sink, "\"granted\":false"),
	  "grounding: the denied pass is audited at the cap");
    row = sink ? sink_line_with(sink, "\"kind\":\"agent_done\"") : NULL;
    CHECK(row && strstr(row, "\"reason\":\"grounding-pass-limit\""),
	  "grounding: agent_done records the cap reason");
    free(row);

    /* 4. Consecutive identical replies collapse to one pane line. The
     * collapse is an audit event, never another user-facing reply. */
    ash_transcript_set_session("ash-unit-reply-collapse");
    set_agent_stub_env(2);
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "reply: SAME-ANSWER\npropose: echo COLLAPSE-MARK");
    snprintf(capture_replies[1], sizeof(capture_replies[1]),
	     "reply: SAME-ANSWER\ndone");
    capture_reply_n = 2; capture_n = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("repeat the answer", NULL, &r);
    CHECK(count_str(r.reply, "SAME-ANSWER") == 1,
	  "collapse: an identical consecutive reply is shown once");
    sink = read_file(ash_transcript_sink_path());
    row = sink ? sink_line_with(sink, "\"kind\":\"reply_collapsed\"") : NULL;
    CHECK(row && strstr(row, "SAME-ANSWER") &&
	  strstr(row, "\"collapsed\":true") && strstr(row, "\"acted\":false"),
	  "collapse: the drop is audited as a non acted event");
    free(row);
    CHECK(sink && count_str(sink, "\"kind\":\"agent_reply\"") == 1,
	  "collapse: no second reply row or pane line is emitted");

    ash_http = ash_http_libcurl;
    unsetenv("ASH_DEBUG");
    clear_agent_stub_env();
    ash_transcript_set_session("ash-unit");
}

static char *
exec_command_field(const char *sink, const char *marker)
{
    char *line = sink_line_with(sink, marker);
    char *cmd = line ? ash_json_get(line, "command") : NULL;
    free(line);
    return cmd;
}

static void
test_protocol_hardening(void)
{
    ash_turn_result_t r;
    char *sink, *cmd, *file;
    const char *path = "/tmp/opencode/ash-unit-proto-heredoc.txt";
    int i;

    ash_transcript_set_session("ash-unit-proto");
    set_agent_stub_env(1);
    setenv("ASH_DEBUG", "1", 1);
    ash_http = capture_http;
    unsetenv("ASH_ATTACH");
    capture_reply_n = 1;

    /* Prose before the first tag is dropped, even on the same line. */
    capture_n = 0;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "internal analysis, not a command\n"
	     "reasoning prefix propose: echo PROSE-CLEAN-MARK\ndone");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol prose", NULL, &r);
    cmd = exec_command_field(read_file(ash_transcript_sink_path()),
			     "echo PROSE-CLEAN-MARK");
    CHECK(cmd && !strcmp(cmd, "echo PROSE-CLEAN-MARK"),
	  "protocol: prose before the first tag is dropped, not executed");
    free(cmd);

    /* Leaked closing markup truncates the open propose; heredoc bytes stay
     * exact and the junk never becomes part of a command. */
    capture_n = 0;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose: cat > %s <<'HD'\n"
	     "  alpha\n"
	     "\tbeta\n"
	     "HD\n"
	     "</parameter>\n"
	     "LEAK-MARK\n"
	     "propose: echo AFTER-LEAK-MARK\n"
	     "done", path);
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol markup", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    {
	char *line = sink ? sink_line_with(sink, "\"command\":\"cat >") : NULL;
	char *c = line ? ash_json_get(line, "command") : NULL;
	CHECK(c && strstr(c, "\n  alpha\n\tbeta\nHD") != NULL &&
	      strstr(c, "</parameter>") == NULL &&
	      strstr(c, "LEAK-MARK") == NULL,
	      "protocol: leaked markup and prose never enter the propose bytes");
	free(c); free(line);
    }
    cmd = exec_command_field(sink, "AFTER-LEAK-MARK");
    CHECK(cmd && !strcmp(cmd, "echo AFTER-LEAK-MARK"),
	  "protocol: the clean propose after the leak still runs");
    free(cmd);
    file = read_file(path);
    CHECK(file && !strcmp(file, "  alpha\n\tbeta\n"),
	  "protocol: genuine heredoc stays byte exact, indentation included");

    /* Closing tags with harness ids and suffixes also close the action. */
    capture_n = 0;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose: echo ID-CLEAN-MARK\n"
	     "</" "think:6124c78e" ">\n"
	     "We should stop here and think about the plan.\n"
	     "We: command not found\n"
	     "propose: echo ID-AFTER-MARK\n"
	     "done");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol tagged leak", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && strstr(sink, "We should stop here") == NULL &&
	  strstr(sink, "We: command not found") == NULL,
	  "protocol: closing tag with an id truncates leaked reasoning");
    cmd = exec_command_field(sink, "ID-AFTER-MARK");
    CHECK(cmd && !strcmp(cmd, "echo ID-AFTER-MARK"),
	  "protocol: a clean propose after an id tag still runs");
    free(cmd);

    /* A markdown fence and a harness token notice also close the action. */
    capture_n = 0;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose: echo BEFORE-FENCE-MARK\n"
	     "```bash\n"
	     "You have 137 weighted tokens left.\n"
	     "propose: echo AFTER-FENCE-MARK\n"
	     "done");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol fence", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    cmd = exec_command_field(sink, "BEFORE-FENCE-MARK");
    CHECK(cmd && !strcmp(cmd, "echo BEFORE-FENCE-MARK"),
	  "protocol: markdown fence closes the propose without entering bytes");
    free(cmd);
    cmd = exec_command_field(sink, "AFTER-FENCE-MARK");
    CHECK(cmd && !strcmp(cmd, "echo AFTER-FENCE-MARK"),
	  "protocol: harness token line is ignored until the next tag");
    free(cmd);

    /* An empty propose is audited with acted false and is never executed. */
    capture_n = 0;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose:\n"
	     "</think>\n"
	     "propose: echo AFTER-MALFORMED-MARK\n"
	     "done");
    snprintf(capture_replies[1], sizeof(capture_replies[1]),
	     "reply: after malformed\ndone");
    capture_reply_n = 2;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol malformed", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && strstr(sink, "\"kind\":\"malformed_proposal\"") != NULL &&
	  strstr(sink, "\"acted\":false") != NULL &&
	  strstr(sink, "\"malformed\":true") != NULL,
	  "protocol: malformed propose is audited with acted false");
    cmd = exec_command_field(sink, "AFTER-MALFORMED-MARK");
    CHECK(cmd && !strcmp(cmd, "echo AFTER-MALFORMED-MARK"),
	  "protocol: loop continues to a clean propose after a malformed one");
    free(cmd);
    CHECK(strstr(r.reply, "reason=done") != NULL,
	  "protocol: a malformed propose does not abort the loop");

    /* Inline closing markup on the first propose line is cut before the
     * shell sees it; the clean command still runs. */
    capture_n = 0;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose: echo INLINE-FIRST-MARK</parameter:6124c78e>\n"
	     "done");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol inline first", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    cmd = exec_command_field(sink, "INLINE-FIRST-MARK");
    CHECK(cmd && !strcmp(cmd, "echo INLINE-FIRST-MARK"),
	  "protocol: inline closing tag on the first propose line is removed");
    free(cmd);
    CHECK(sink && strstr(sink, "</parameter") == NULL,
	  "protocol: inline markup never reaches the executed command event");

    /* The same cut applies to continuation lines of a propose. The marker
     * has no closing '>' here, so whole-line structural_stop does not see
     * it and the inline truncation is the only guard. */
    capture_n = 0;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose:\n"
	     "echo INLINE-CONT-MARK</think:6124c78e\n"
	     "done");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol inline continuation", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    cmd = exec_command_field(sink, "INLINE-CONT-MARK");
    CHECK(cmd && strstr(cmd, "echo INLINE-CONT-MARK") != NULL &&
	  strstr(cmd, "</think") == NULL,
	  "protocol: inline closing tag on a continuation line is removed");
    free(cmd);

    /* Literal XML in a reply, including a heredoc body, is not a propose,
     * so the bytes are left alone. */
    capture_n = 0;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "reply: literal <item>value</item> in a reply\n"
	     "cat > %s <<'HD'\n"
	     "  <item attr=\"x\">value\n"
	     "HD\n"
	     "done", path);
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol literal xml in reply", NULL, &r);
    CHECK(strstr(r.reply, "literal <item>value</item> in a reply") != NULL,
	  "protocol: literal XML in a reply is untouched");
    CHECK(strstr(r.reply, "<item attr=\"x\">value") != NULL,
	  "protocol: literal XML in a heredoc body of a reply is untouched");

    /* A propose whose only text is inline markup becomes empty. It is
     * audited as malformed with acted false and is never executed. */
    capture_n = 0;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose: </think:6124c78e\n"
	     "propose: echo AFTER-EMPTY-MARK\n"
	     "done");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol inline empty", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    {
	char *line = sink ? sink_line_with(sink,
					   "\"kind\":\"malformed_proposal\"") : NULL;
	CHECK(line != NULL && strstr(line, "\"acted\":false") != NULL &&
	      strstr(line, "\"malformed\":true") != NULL,
	      "protocol: inline truncation to empty is audited with acted false");
	free(line);
    }
    CHECK(sink && strstr(sink, "\"command\":\"</think") == NULL,
	  "protocol: inline-only propose is never sent to the shell");
    cmd = exec_command_field(sink, "AFTER-EMPTY-MARK");
    CHECK(cmd && !strcmp(cmd, "echo AFTER-EMPTY-MARK"),
	  "protocol: loop continues after an inline-empty propose");
    free(cmd);

    /* A bare trailing '<', with no slash and no closing '>', is the fragment
     * seen in daily driving. It must not reach sh as a syntax error. */
    capture_n = 0;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose: echo INLINE-BARE-MARK<\ndone");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol bare inline", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    cmd = exec_command_field(sink, "INLINE-BARE-MARK");
    CHECK(cmd && !strcmp(cmd, "echo INLINE-BARE-MARK"),
	  "protocol: a bare trailing '<' is cut before execution");
    free(cmd);

    /* A heredoc body is byte-exact even when it contains inline markup and a
     * line that looks like a protocol tag or a structural closing tag. */
    capture_n = 0;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose: cat > %s <<'HDOC2' # HEREDOC-BODY-MARK\n"
	     "  <item attr=\"x\">value</item>\n"
	     "</think>\n"
	     "reply: not a tag\n"
	     "HDOC2\n"
	     "done", path);
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol heredoc body", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    {
	char *line = sink ? sink_line_with(sink, "HEREDOC-BODY-MARK") : NULL;
	char *c = line ? ash_json_get(line, "command") : NULL;
	CHECK(c && strstr(c, "  <item attr=\"x\">value</item>\n"
			      "</think>\nreply: not a tag\nHDOC2") != NULL,
	      "protocol: heredoc body keeps markup and tag-like lines verbatim");
	free(c); free(line);
    }
    file = read_file(path);
    CHECK(file && strstr(file, "<item attr=\"x\">value</item>") != NULL &&
	  strstr(file, "</think>") != NULL &&
	  strstr(file, "reply: not a tag") != NULL,
	  "protocol: a valid heredoc with markup in its body is not rejected");

    /* The live failure: a real command, a blank line, then reasoning prose.
     * The blank line and everything after it up to the next tag is not a
     * command: no narrative line may reach sh or the pane as a "> " line. */
    ash_transcript_set_session("ash-unit-proto-blank");
    capture_n = 0;
    capture_reply_n = 1;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose: printf 'BLANK-CMD-MARK\\n'\n"
	     "\n"
	     "The transcript shows the user executed commands and outputs.\n"
	     "My propose commands may have run and I should see outputs.\n"
	     "propose: echo AFTER-BLANK-MARK\n"
	     "done");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol blank prose", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    cmd = exec_command_field(sink, "BLANK-CMD-MARK");
    CHECK(cmd && !strcmp(cmd, "printf 'BLANK-CMD-MARK\\n'"),
	  "protocol: a blank line after a command cuts the following prose");
    free(cmd);
    CHECK(sink && strstr(sink, "The transcript shows") == NULL &&
	  strstr(sink, "I should see outputs") == NULL,
	  "protocol: narrative prose after a blank line never enters a command");
    CHECK(!strstr(r.reply, "> The transcript shows"),
	  "protocol: no narrative line is shown as a command on the pane");
    cmd = exec_command_field(sink, "AFTER-BLANK-MARK");
    CHECK(cmd && !strcmp(cmd, "echo AFTER-BLANK-MARK"),
	  "protocol: a clean propose after the prose still runs");
    free(cmd);

    /* A blank line inside a real multi-line command is not prose: the block
     * closer on the next line keeps the blank line in the command bytes. */
    ash_transcript_set_session("ash-unit-proto-blankcmd");
    capture_n = 0;
    capture_reply_n = 1;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose: if true; then\n"
	     "\n"
	     "  printf 'BLANK-CMD-KEEP\\n'\n"
	     "fi\n"
	     "done");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol blank command", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    cmd = exec_command_field(sink, "BLANK-CMD-KEEP");
    CHECK(cmd && strstr(cmd, "if true; then\n\n  printf 'BLANK-CMD-KEEP\\n'\nfi"),
	  "protocol: a blank line before a block closer stays byte exact");
    free(cmd);

    /* Harness reasoning markers with ids, in both spellings, never enter
     * reply, action or command text. The narrative that follows an opening
     * marker on the same line is part of the leak and is cut with it. */
    {
	char *clean;
	clean = ash_clean_display_reply(
	    "Plain answer<!-- think:6124c78e -->Let me see the output.");
	CHECK(clean && !strcmp(clean, "Plain answer"),
	      "protocol: id-tagged opening marker and narrative are cut");
	free(clean);
	clean = ash_clean_display_reply(
	    "machine note<!-- think:9f10ab -->Checking the plan now.");
	CHECK(clean && !strcmp(clean, "machine note"),
	      "protocol: the HTML-comment spelling is cut as well");
	free(clean);
	clean = ash_clean_display_reply("Second answer</parameter:77aa33>");
	CHECK(clean && !strcmp(clean, "Second answer"),
	      "protocol: an id-tagged closing marker is cut from reply text");
	free(clean);
    }
    ash_transcript_set_session("ash-unit-proto-marker");
    capture_n = 0;
    capture_reply_n = 1;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "reply: Plain answer<!-- think:6124c78e -->Let me see the output.\n"
	     "state: machine note<!-- think:9f10ab -->Checking the plan now.\n"
	     "propose: echo MARK-BEFORE-ID</think:6124c78e>\n"
	     "reply: Second answer</parameter:77aa33>\n"
	     "done");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol open markers", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    CHECK(strstr(r.reply, "<!-- think") == NULL &&
	  strstr(r.reply, "Let me see the output") == NULL &&
	  strstr(r.reply, "Checking the plan") == NULL &&
	  strstr(r.reply, "</parameter") == NULL,
	  "protocol: leaked markers and narrative never show on the pane");
    {
	char *line = sink ? sink_line_with(sink, "\"kind\":\"agent_action\"") : NULL;
	CHECK(line != NULL && strstr(line, "<!-- think") == NULL &&
	      strstr(line, "Checking the plan") == NULL &&
	      strstr(line, "machine note") != NULL,
	      "protocol: harness markers never enter action text");
	free(line);
    }
    cmd = exec_command_field(sink, "MARK-BEFORE-ID");
    CHECK(cmd && !strcmp(cmd, "echo MARK-BEFORE-ID"),
	  "protocol: an id-tagged closing marker is cut from the command bytes");
    free(cmd);

    /* A propose that contains only prose after its blank line reduces to no
     * command. It is audited with acted false and is never executed. */
    ash_transcript_set_session("ash-unit-proto-prose");
    capture_n = 0;
    capture_reply_n = 1;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose:\n"
	     "\n"
	     "The transcript shows the user executed commands and outputs.\n"
	     "propose: echo AFTER-PROSE-MARK\n"
	     "done");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol prose only", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    {
	char *line = sink ? sink_line_with(sink,
					   "\"kind\":\"malformed_proposal\"") : NULL;
	CHECK(line != NULL && strstr(line, "\"acted\":false") != NULL &&
	      strstr(line, "\"malformed\":true") != NULL,
	      "protocol: prose-only propose is malformed with acted false");
	free(line);
    }
    CHECK(sink && strstr(sink, "\"command\":\"The transcript") == NULL &&
	  strstr(sink, "The transcript shows") == NULL,
	  "protocol: prose-only propose is never sent to the shell");
    cmd = exec_command_field(sink, "AFTER-PROSE-MARK");
    CHECK(cmd && !strcmp(cmd, "echo AFTER-PROSE-MARK"),
	  "protocol: loop continues after a prose-only propose");
    free(cmd);

    /* Blank lines inside a heredoc are document bytes, not prose boundaries.
     * Every byte between the delimiter and its close stays exact. */
    ash_transcript_set_session("ash-unit-proto-hdblank");
    capture_n = 0;
    capture_reply_n = 1;
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "propose: cat > %s <<'HDBLANK'\n"
	     "  alpha\n"
	     "\n"
	     "  beta\n"
	     "\n"
	     "HDBLANK\n"
	     "done", path);
    memset(&r, 0, sizeof(r));
    ash_agent_turn("protocol heredoc blanks", NULL, &r);
    sink = read_file(ash_transcript_sink_path());
    {
	char *line = sink ? sink_line_with(sink, "HDBLANK") : NULL;
	char *c = line ? ash_json_get(line, "command") : NULL;
	CHECK(c && strstr(c, "  alpha\n\n  beta\n\nHDBLANK") != NULL,
	      "protocol: blank lines in a heredoc stay byte exact");
	free(c); free(line);
    }
    file = read_file(path);
    CHECK(file && !strcmp(file, "  alpha\n\n  beta\n\n"),
	  "protocol: the heredoc file keeps its blank lines verbatim");

    unlink(path);
    for (i = 0; i < 4; i++)
	capture_replies[i][0] = '\0';
    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
    unsetenv("ASH_DEBUG");
    ash_transcript_set_session("ash-unit");
}

/* ---- bounded provider recovery in the same turn ---- */
static int  rec_calls, rec_fail_until;
static int  rec_timeouts[16];
static char rec_bodies[16][65536];

static int
recover_http(const char *url, const char *const *headers, const char *body,
	     int timeout_s, char **out, char *err, size_t errcap)
{
    int i = rec_calls++;
    if (i < 0 || i >= 16)
	i = 15;
    snprintf(rec_bodies[i], sizeof(rec_bodies[0]), "%s", body ? body : "");
    rec_timeouts[i] = timeout_s;
    if (i < rec_fail_until) {
	snprintf(err, errcap, "simulated provider outage %d", i);
	*out = NULL;
	return -1;
    }
    return stub_http(url, headers, body, timeout_s, out, err, errcap);
}

static void
rec_stub_init(int fail_until)
{
    int i;
    rec_calls = 0;
    rec_fail_until = fail_until;
    for (i = 0; i < 16; i++) {
	rec_bodies[i][0] = '\0';
	rec_timeouts[i] = 0;
    }
}

static void
test_provider_recovery_success(void)
{
    ash_turn_result_t r;
    char *sink;
    const char *a, *b, *end;
    size_t plen;

    ash_transcript_set_session("ash-unit-recover-ok");
    set_agent_stub_env(2);
    setenv("ASH_DEBUG", "1", 1);
    unsetenv("ASH_ATTACH");
    rec_stub_init(3);                    /* initial call + two existing retries */
    ash_http = recover_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":"
	     "\"reply: recovered\\ndone\"}}]}");
    memset(&r, 0, sizeof(r));
    ash_agent_turn("recover me", NULL, &r);

    CHECK(rec_calls == 4,
	  "recovery: success comes on the first bounded recovery attempt");
    CHECK(strstr(r.reply, "recovered") != NULL &&
	  strstr(r.reply, "reason=done") != NULL &&
	  strstr(r.reply, "no reply") == NULL,
	  "recovery: the same turn completes normally after recovery");
    CHECK(rec_bodies[3] && strstr(rec_bodies[3],
	  "The previous provider call failed") != NULL &&
	  strstr(rec_bodies[3], "Please continue the task") != NULL,
	  "recovery: a USER note asks the provider to continue");
    a = strstr(rec_bodies[0], "\"messages\":[");
    b = strstr(rec_bodies[3], "\"messages\":[");
    end = a ? strstr(a, "],\"reasoning_effort\"") : NULL;
    plen = (a && end) ? (size_t) (end - a) : 0;
    CHECK(plen > 0 && b && !strncmp(a, b, plen) && b[plen] == ',',
	  "recovery: earlier elements stay byte identical for caching");
    CHECK(rec_timeouts[3] > 0 && rec_timeouts[3] <= 15,
	  "recovery: per-attempt timeout is short and bounded");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && count_str(sink, "\"kind\":\"provider_recovery\"") == 1 &&
	  strstr(sink, "\"attempt\":1") != NULL,
	  "recovery: one provider_recovery event with attempt and error");

    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
    unsetenv("ASH_DEBUG");
    ash_transcript_set_session("ash-unit");
}

static void
test_provider_recovery_exhausted(void)
{
    ash_turn_result_t r;
    char *sink;

    ash_transcript_set_session("ash-unit-recover-fail");
    set_agent_stub_env(2);
    setenv("ASH_DEBUG", "1", 1);
    unsetenv("ASH_ATTACH");
    rec_stub_init(999);                  /* every call fails */
    ash_http = recover_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("recover me", NULL, &r);

    CHECK(rec_calls == 5,
	  "recovery: three standard calls plus two bounded attempts, then stop");
    CHECK(strstr(r.reply, "reason=provider-error") != NULL &&
	  strstr(r.reply, "no reply") != NULL,
	  "recovery: exhausted budget stops with provider-error and keeps the message");
    CHECK(rec_timeouts[3] > 0 && rec_timeouts[3] <= 15 &&
	  rec_timeouts[4] > 0 && rec_timeouts[4] <= 15,
	  "recovery: both extra attempts use the bounded timeout");
    sink = read_file(ash_transcript_sink_path());
    CHECK(sink && count_str(sink, "\"kind\":\"provider_recovery\"") == 2,
	  "recovery: exactly two recovery events are audited");
    CHECK(sink && count_str(sink, "\"attempt\":2") == 1,
	  "recovery: second attempt is recorded and no third is tried");

    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
    unsetenv("ASH_DEBUG");
    ash_transcript_set_session("ash-unit");
}

/* ---- standing instructions quoted into the system element ---- */
static char *
instr_system(void)
{
    return ash_json_get(stub_body, "messages[0].content");
}

static void
instr_setup(const char *home, const char *dir)
{
    setenv("HOME", home, 1);
    unsetenv("ASH_NO_INSTRUCTIONS");
    unsetenv("ASH_INSTRUCTION_FALLBACKS");
    unsetenv("ASH_INSTRUCTION_ORDER");
    unsetenv("CODEX_HOME");
    set_agent_stub_env(1);
    setenv("ASH_DEBUG", "1", 1);
    ash_http = stub_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":\"done\"}}]}");
    if (chdir(dir) != 0)
	printf("instr_setup: could not enter %s\n", dir);
}

static char *
instr_turn(const char *query, ash_turn_result_t *r)
{
    memset(r, 0, sizeof(*r));
    ash_agent_turn(query, NULL, r);
    return instr_system();
}

static void
instr_mkdir(const char *parent, const char *name)
{
    char p[1200];
    snprintf(p, sizeof(p), "%s/%s", parent, name);
    mkdir(p, 0700);
}

static void
instr_put(const char *dir, const char *name, const char *body)
{
    char p[1200];
    snprintf(p, sizeof(p), "%s/%s", dir, name);
    write_file(p, body);
}

static void
instr_rm(const char *dir, const char *name)
{
    char p[1200];
    snprintf(p, sizeof(p), "%s/%s", dir, name);
    unlink(p);
}

static int
instr_before(const char *text, const char *a, const char *b)
{
    const char *pa = text ? strstr(text, a) : NULL;
    const char *pb = text ? strstr(text, b) : NULL;
    return pa && pb && pa < pb;
}

static void
test_standing_instructions(void)
{
    ash_turn_result_t r;
    char oldcwd[4096], p[1200], q[1200], z[1200], cur[1200], home[1200];
    char ocdir[1200], body[40100], canon[4096], heading[1300];
    char *sys, *base, *opt;
    const char *scan;
    int i, nz;

    if (!getcwd(oldcwd, sizeof(oldcwd)))
	snprintf(oldcwd, sizeof(oldcwd), ".");

    /* Clean baseline: no instruction files on HOME or on the cwd path. */
    snprintf(home, sizeof(home), "%s/instr-clean-home", TMP);
    mkdir(home, 0700);
    snprintf(p, sizeof(p), "%s/instr-clean", TMP);
    mkdir(p, 0700);
    instr_setup(home, p);
    base = instr_turn("instructions baseline", &r);
    CHECK(base && count_str(base, "Instructions from:") == 0 &&
	  strstr(r.reply, "reason=done") != NULL,
	  "instr: clean cwd keeps the original system element and finishes");
    CHECK(base && strstr(base, INSTR_DIRECTIVE) && strstr(base, SKILL_DIRECTIVE),
	  "instr: base prompt carries the instruction and skill directives");

    /* Two provider calls in one text-only turn with no instruction files.
     * Earlier elements must stay byte-identical for the wire cache. */
    setenv("ASH_TURNS", "2", 1);
    snprintf(capture_replies[0], sizeof(capture_replies[0]),
	     "reply: checking\npropose: echo INSTR-PLAIN-MARK");
    snprintf(capture_replies[1], sizeof(capture_replies[1]),
	     "reply: done\ndone");
    capture_reply_n = 2;
    capture_n = 0;
    ash_http = capture_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("instructions clean prefix", NULL, &r);
    {
	const char *a = strstr(capture_bodies[0], "\"messages\":[");
	const char *b = strstr(capture_bodies[1], "\"messages\":[");
	const char *end = a ? strstr(a, "],\"reasoning_effort\"") : NULL;
	size_t plen = (a && end) ? (size_t) (end - a) : 0;
	CHECK(capture_n == 2 && plen > 0 && b && !strncmp(a, b, plen) &&
	      b[plen] == ',',
	      "instr: text-only wire prefix stays byte-identical with no files");
    }
    ash_http = stub_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":\"done\"}}]}");
    setenv("ASH_TURNS", "1", 1);
    capture_reply_n = 0;

    /* One file per directory and strict name precedence. */
    snprintf(p, sizeof(p), "%s/instr-precedence", TMP);
    mkdir(p, 0700);
    instr_put(p, "AGENTS.override.md", "OVERRIDE-MARK: top.\n");
    instr_put(p, "AGENTS.md", "AGENTS-MARK: second.\n");
    instr_put(p, "CLAUDE.md", "CLAUDE-MARK: third.\n");
    instr_put(p, "TEAM_GUIDE.md", "TEAM-MARK: extra fallback.\n");
    instr_setup(home, p);
    setenv("ASH_INSTRUCTION_FALLBACKS", "TEAM_GUIDE.md", 1);
    sys = instr_turn("instructions precedence", &r);
    CHECK(sys && count_str(sys, "Instructions from:") == 1 &&
	  strstr(sys, "OVERRIDE-MARK") && !strstr(sys, "AGENTS-MARK") &&
	  !strstr(sys, "CLAUDE-MARK") && !strstr(sys, "TEAM-MARK"),
	  "instr: AGENTS.override.md wins and one file loads per directory");
    CHECK(sys && strstr(sys, "You are ash, the agent inside the owner's zsh.") == sys &&
	  count_str(stub_body, "OVERRIDE-MARK") == 1,
	  "instr: SYSTEM_PROMPT stays the exact prefix and text stays in system");
    CHECK(sys && strstr(sys, "Output rules. These bound every reply:") != NULL &&
	  strstr(sys, "under roughly 240 characters") != NULL &&
	  strstr(sys, "state: is for machine logs only") != NULL &&
	  strstr(sys, "Never emit done after a single") != NULL &&
	  strstr(sys, "A long command returns a shell id") == NULL,
	  "instr: output rules are in the system element and background claims are gone");
    CHECK(instr_before(sys, INSTR_DIRECTIVE, "Instructions from:") &&
	  instr_before(sys, SKILL_DIRECTIVE, "Instructions from:"),
	  "instr: loaded-file headings remain after the prompt directives");
    free(sys); sys = NULL;

    /* CLAUDE.md only when AGENTS.md is missing or empty. */
    snprintf(p, sizeof(p), "%s/instr-fallback", TMP);
    mkdir(p, 0700);
    instr_put(p, "CLAUDE.md", "CLAUDE-ONLY-MARK: fallback.\n");
    instr_setup(home, p);
    sys = instr_turn("instructions claude fallback", &r);
    CHECK(sys && strstr(sys, "CLAUDE-ONLY-MARK") &&
	  count_str(sys, "Instructions from:") == 1,
	  "instr: CLAUDE.md loads when no AGENTS.md exists");
    free(sys); sys = NULL;
    instr_put(p, "AGENTS.md", "");
    instr_setup(home, p);
    sys = instr_turn("instructions empty agents", &r);
    CHECK(sys && strstr(sys, "CLAUDE-ONLY-MARK"),
	  "instr: an empty AGENTS.md is skipped and CLAUDE.md still wins");
    free(sys); sys = NULL;
    instr_put(p, "AGENTS.md", "AGENTS-NONEMPTY-MARK: wins.\n");
    instr_setup(home, p);
    sys = instr_turn("instructions nonempty agents", &r);
    CHECK(sys && strstr(sys, "AGENTS-NONEMPTY-MARK") &&
	  !strstr(sys, "CLAUDE-ONLY-MARK"),
	  "instr: non-empty AGENTS.md suppresses CLAUDE.md in the same directory");
    free(sys); sys = NULL;

    /* Environment fallback list extends the built-in list. */
    snprintf(p, sizeof(p), "%s/instr-fb-extra", TMP);
    mkdir(p, 0700);
    instr_put(p, "EXTRA_GUIDE.md", "EXTRA-MARK: env fallback.\n");
    instr_setup(home, p);
    setenv("ASH_INSTRUCTION_FALLBACKS", "TEAM_GUIDE.md:EXTRA_GUIDE.md", 1);
    sys = instr_turn("instructions extra fallback", &r);
    CHECK(sys && strstr(sys, "EXTRA-MARK"),
	  "instr: colon-separated env fallback names are searched");
    free(sys); sys = NULL;

    snprintf(p, sizeof(p), "%s/instr-fb-team", TMP);
    mkdir(p, 0700);
    instr_put(p, "TEAM_GUIDE.md", "TEAM-MARK: first env fallback.\n");
    instr_put(p, "EXTRA_GUIDE.md", "EXTRA-MARK: later env fallback.\n");
    instr_setup(home, p);
    setenv("ASH_INSTRUCTION_FALLBACKS", "TEAM_GUIDE.md:EXTRA_GUIDE.md", 1);
    sys = instr_turn("instructions fallback order", &r);
    CHECK(sys && strstr(sys, "TEAM-MARK") && !strstr(sys, "EXTRA-MARK"),
	  "instr: env fallback names keep their colon order");
    free(sys); sys = NULL;

    snprintf(p, sizeof(p), "%s/instr-fb-builtin", TMP);
    mkdir(p, 0700);
    instr_put(p, "CLAUDE.md", "BUILTIN-FB-MARK: built-in fallback.\n");
    instr_put(p, "TEAM_GUIDE.md", "TEAM-MARK: env fallback.\n");
    instr_setup(home, p);
    setenv("ASH_INSTRUCTION_FALLBACKS", "../BAD.md:TEAM_GUIDE.md", 1);
    sys = instr_turn("instructions builtin fallback", &r);
    CHECK(sys && strstr(sys, "BUILTIN-FB-MARK") && !strstr(sys, "TEAM-MARK"),
	  "instr: built-in CLAUDE.md beats env fallbacks, unsafe names ignored");
    free(sys); sys = NULL;

    /* Global scope: opencode config, then Codex home, then Claude home. */
    snprintf(home, sizeof(home), "%s/instr-ghome", TMP);
    mkdir(home, 0700);
    instr_mkdir(home, ".config");
    instr_mkdir(home, ".config/opencode");
    snprintf(ocdir, sizeof(ocdir), "%s/.config/opencode", home);
    instr_put(ocdir, "AGENTS.override.md", "GLOBAL-OVERRIDE-MARK: first.\n");
    instr_put(ocdir, "AGENTS.md", "GLOBAL-OPENCODE-MARK: second.\n");
    snprintf(p, sizeof(p), "%s/instr-clean", TMP);
    instr_setup(home, p);
    sys = instr_turn("instructions global override", &r);
    CHECK(sys && strstr(sys, "GLOBAL-OVERRIDE-MARK") &&
	  !strstr(sys, "GLOBAL-OPENCODE-MARK") &&
	  count_str(sys, "Instructions from:") == 1,
	  "instr: global AGENTS.override.md wins over AGENTS.md");
    snprintf(cur, sizeof(cur), "%s/AGENTS.override.md", ocdir);
    if (!realpath(cur, canon))
	snprintf(canon, sizeof(canon), "%s", cur);
    snprintf(heading, sizeof(heading), "Instructions from: %s", canon);
    CHECK(sys && strstr(sys, heading),
	  "instr: global heading names the real canonical file path");
    free(sys); sys = NULL;

    snprintf(cur, sizeof(cur), "%s/instr-codex-home", TMP);
    mkdir(cur, 0700);
    instr_put(cur, "AGENTS.override.md", "CODEX-OVERRIDE-MARK: third.\n");
    instr_put(cur, "AGENTS.md", "CODEX-AGENTS-MARK: fourth.\n");
    instr_rm(ocdir, "AGENTS.override.md");
    instr_setup(home, p);
    setenv("CODEX_HOME", cur, 1);
    sys = instr_turn("instructions opencode beats codex home", &r);
    CHECK(sys && strstr(sys, "GLOBAL-OPENCODE-MARK") &&
	  !strstr(sys, "CODEX-OVERRIDE-MARK") &&
	  !strstr(sys, "CODEX-AGENTS-MARK"),
	  "instr: an opencode global file beats CODEX_HOME files");
    free(sys); sys = NULL;
    instr_rm(ocdir, "AGENTS.md");
    instr_setup(home, p);
    setenv("CODEX_HOME", cur, 1);
    sys = instr_turn("instructions codex override", &r);
    CHECK(sys && strstr(sys, "CODEX-OVERRIDE-MARK") &&
	  !strstr(sys, "CODEX-AGENTS-MARK"),
	  "instr: CODEX_HOME AGENTS.override.md wins when opencode has no file");
    free(sys); sys = NULL;
    instr_rm(cur, "AGENTS.override.md");
    instr_setup(home, p);
    setenv("CODEX_HOME", cur, 1);
    sys = instr_turn("instructions codex agents", &r);
    CHECK(sys && strstr(sys, "CODEX-AGENTS-MARK"),
	  "instr: CODEX_HOME AGENTS.md is the second Codex home choice");
    free(sys); sys = NULL;

    instr_mkdir(home, ".codex");
    snprintf(z, sizeof(z), "%s/.codex", home);
    instr_put(z, "AGENTS.md", "DEFAULT-CODEX-MARK: fifth.\n");
    instr_setup(home, p);
    sys = instr_turn("instructions default codex home", &r);
    CHECK(sys && strstr(sys, "DEFAULT-CODEX-MARK"),
	  "instr: default Codex home is $HOME/.codex");
    free(sys); sys = NULL;
    instr_rm(z, "AGENTS.md");
    instr_mkdir(home, ".claude");
    snprintf(z, sizeof(z), "%s/.claude", home);
    instr_put(z, "CLAUDE.md", "CLAUDE-GLOBAL-MARK: sixth.\n");
    instr_setup(home, p);
    sys = instr_turn("instructions claude global", &r);
    CHECK(sys && strstr(sys, "CLAUDE-GLOBAL-MARK"),
	  "instr: $HOME/.claude/CLAUDE.md is the last global fallback");
    free(sys); sys = NULL;
    instr_put(ocdir, "AGENTS.override.md", "");
    instr_put(ocdir, "AGENTS.md", "GLOBAL-AFTER-EMPTY: wins.\n");
    instr_setup(home, p);
    sys = instr_turn("instructions empty global", &r);
    CHECK(sys && strstr(sys, "GLOBAL-AFTER-EMPTY") &&
	  !strstr(sys, "CLAUDE-GLOBAL-MARK"),
	  "instr: an empty global override is skipped for the next global file");
    free(sys); sys = NULL;

    /* Order is a switch: opencode nearest first, codex root first. */
    snprintf(home, sizeof(home), "%s/instr-clean-home", TMP);
    snprintf(p, sizeof(p), "%s/instr-order", TMP);
    mkdir(p, 0700);
    instr_put(p, "AGENTS.md", "ORDER-ROOT-MARK\n");
    instr_mkdir(p, "a");
    snprintf(q, sizeof(q), "%s/a", p);
    instr_put(q, "AGENTS.md", "ORDER-MID-MARK\n");
    instr_mkdir(q, "b");
    snprintf(cur, sizeof(cur), "%s/b", q);
    instr_put(cur, "AGENTS.md", "ORDER-LEAF-MARK\n");

    instr_setup(home, cur);
    sys = instr_turn("instructions opencode order", &r);
    CHECK(instr_before(sys, "ORDER-LEAF-MARK", "ORDER-MID-MARK") &&
	  instr_before(sys, "ORDER-MID-MARK", "ORDER-ROOT-MARK"),
	  "instr: default opencode order is cwd outward to root");
    free(sys); sys = NULL;

    instr_setup(home, cur);
    setenv("ASH_INSTRUCTION_ORDER", "codex", 1);
    sys = instr_turn("instructions codex order", &r);
    CHECK(instr_before(sys, "ORDER-ROOT-MARK", "ORDER-MID-MARK") &&
	  instr_before(sys, "ORDER-MID-MARK", "ORDER-LEAF-MARK"),
	  "instr: ASH_INSTRUCTION_ORDER=codex loads root down to cwd");
    free(sys); sys = NULL;

    /* Dedupe by bytes and by canonical path, still one file per directory. */
    snprintf(p, sizeof(p), "%s/instr-dupe", TMP);
    mkdir(p, 0700);
    instr_put(p, "AGENTS.md", "DISTINCT-MARK: different ancestor.\n");
    instr_mkdir(p, "a");
    snprintf(q, sizeof(q), "%s/a", p);
    instr_put(q, "AGENTS.md", "CANON-MARK: same bytes.\n");
    instr_put(q, "CLAUDE.md", "DUPE-OTHER-MARK: ignored in same dir.\n");
    instr_mkdir(q, "b");
    snprintf(cur, sizeof(cur), "%s/b", q);
    instr_put(cur, "AGENTS.md", "CANON-MARK: same bytes.\n");

    instr_setup(home, cur);
    sys = instr_turn("instructions dedupe", &r);
    CHECK(count_str(sys, "CANON-MARK") == 1 &&
	  count_str(sys, "Instructions from:") == 2 &&
	  strstr(sys, "DISTINCT-MARK") && !strstr(sys, "DUPE-OTHER-MARK"),
	  "instr: duplicate bytes load once and one file per directory holds");
    free(sys); sys = NULL;

    snprintf(z, sizeof(z), "%s/instr-dupe-home", TMP);
    mkdir(z, 0700);
    instr_mkdir(z, ".config");
    instr_mkdir(z, ".config/opencode");
    snprintf(ocdir, sizeof(ocdir), "%s/.config/opencode", z);
    snprintf(cur, sizeof(cur), "%s/AGENTS.md", ocdir);
    unlink(cur);
    snprintf(body, sizeof(body), "%s/instr-dupe/a/AGENTS.md", TMP);
    symlink(body, cur);
    instr_setup(z, q);
    sys = instr_turn("instructions canonical", &r);
    CHECK(count_str(sys, "CANON-MARK") == 1 &&
	  count_str(sys, "Instructions from:") == 2 &&
	  !strstr(sys, "DUPE-OTHER-MARK"),
	  "instr: global symlink and project file share one canonical path");
    free(sys); sys = NULL;

    /* File count bound, nearest directories first by default. */
    snprintf(cur, sizeof(cur), "%s/instr-depth", TMP);
    mkdir(cur, 0700);
    for (i = 1; i <= 10; i++) {
	snprintf(z, sizeof(z), "%s/d%d", cur, i);
	mkdir(z, 0700);
	snprintf(q, sizeof(q), "%s/AGENTS.md", z);
	snprintf(body, sizeof(body), "DEPTH-%d-MARK\n", i);
	write_file(q, body);
	snprintf(cur, sizeof(cur), "%s", z);
    }
    instr_setup(home, cur);
    sys = instr_turn("instructions count cap", &r);
    CHECK(count_str(sys, "Instructions from:") == 8,
	  "instr: at most eight instruction files load");
    CHECK(sys && strstr(sys, "DEPTH-10-MARK") && strstr(sys, "DEPTH-3-MARK"),
	  "instr: the eight directories nearest cwd load in order");
    CHECK(!strstr(sys, "DEPTH-2-MARK") && !strstr(sys, "DEPTH-1-MARK"),
	  "instr: files past the count cap are skipped");
    free(sys); sys = NULL;

    /* Synthetic dependency and VCS trees are never searched. */
    snprintf(p, sizeof(p), "%s/instr-skip", TMP);
    mkdir(p, 0700);
    snprintf(q, sizeof(q), "%s/node_modules", p);
    mkdir(q, 0700);
    snprintf(cur, sizeof(cur), "%s/inner", q);
    mkdir(cur, 0700);
    instr_put(q, "AGENTS.md", "SKIP-NODE-MARK\n");
    instr_put(cur, "CLAUDE.md", "SKIP-INNER-MARK\n");
    instr_setup(home, cur);
    sys = instr_turn("instructions node_modules", &r);
    CHECK(sys && !strstr(sys, "SKIP-NODE-MARK") &&
	  !strstr(sys, "SKIP-INNER-MARK") &&
	  count_str(sys, "Instructions from:") == 0 &&
	  strstr(r.reply, "reason=done") != NULL,
	  "instr: node_modules paths and their children are skipped");
    free(sys); sys = NULL;

    snprintf(p, sizeof(p), "%s/instr-skip/.git", TMP);
    mkdir(p, 0700);
    snprintf(q, sizeof(q), "%s/inner", p);
    mkdir(q, 0700);
    instr_put(p, "AGENTS.md", "SKIP-GIT-MARK\n");
    instr_setup(home, q);
    sys = instr_turn("instructions git tree", &r);
    CHECK(sys && !strstr(sys, "SKIP-GIT-MARK") &&
	  count_str(sys, "Instructions from:") == 0,
	  "instr: .git paths and their children are skipped");
    free(sys); sys = NULL;

    /* Total byte cap truncates the file with a visible marker. */
    snprintf(p, sizeof(p), "%s/instr-cap", TMP);
    mkdir(p, 0700);
    memset(body, 'C', 40000);
    memcpy(body + 40000, "CAP-TAIL-MARK\n", 14);
    body[40014] = '\0';
    instr_put(p, "AGENTS.md", body);
    instr_setup(home, p);
    sys = instr_turn("instructions byte cap", &r);
    CHECK(sys && strstr(sys, "[ash: instruction text truncated]") != NULL,
	  "instr: total byte cap adds a clear truncation marker");
    CHECK(!strstr(stub_body, "CAP-TAIL-MARK"),
	  "instr: bytes past the cap never reach the provider");
    scan = sys ? strstr(sys, "Instructions from:") : NULL;
    if (scan) {
	scan = strchr(scan, '\n');
	if (scan)
	    scan++;
    }
    nz = 0;
    for (; scan && *scan; scan++)
	if (*scan == 'C')
	    nz++;
    CHECK(nz == 32768, "instr: instruction text is capped at 32768 bytes");
    free(sys); sys = NULL;

    /* Missing, dangling and non regular files are skipped without a fail. */
    snprintf(p, sizeof(p), "%s/instr-miss", TMP);
    mkdir(p, 0700);
    snprintf(q, sizeof(q), "%s/AGENTS.md", p);
    mkdir(q, 0700);
    snprintf(q, sizeof(q), "%s/CLAUDE.md", p);
    unlink(q);
    symlink("nowhere-target", q);
    instr_setup(home, p);
    sys = instr_turn("instructions missing files", &r);
    CHECK(sys && count_str(sys, "Instructions from:") == 0 &&
	  strstr(r.reply, "reason=done") != NULL,
	  "instr: broken and non regular instruction files never break a turn");
    free(sys); sys = NULL;

    /* The opt-out is byte stable even with global and project files present. */
    snprintf(home, sizeof(home), "%s/instr-ghome", TMP);
    snprintf(p, sizeof(p), "%s/instr-precedence", TMP);
    instr_setup(home, p);
    setenv("ASH_NO_INSTRUCTIONS", "1", 1);
    opt = instr_turn("instructions opt out", &r);
    CHECK(opt && base && !strcmp(opt, base),
	  "instr: ASH_NO_INSTRUCTIONS=1 restores the exact old system element");
    CHECK(opt && strstr(opt, INSTR_DIRECTIVE) && strstr(opt, SKILL_DIRECTIVE),
	  "instr: opt-out system element still carries both directives");
    CHECK(count_str(stub_body, "Instructions from:") == 0,
	  "instr: opt-out wire body carries no instruction text");
    free(opt); free(base);

    if (chdir(oldcwd) != 0) { }
    setenv("HOME", TMP, 1);
    unsetenv("ASH_NO_INSTRUCTIONS");
    unsetenv("ASH_INSTRUCTION_FALLBACKS");
    unsetenv("ASH_INSTRUCTION_ORDER");
    unsetenv("CODEX_HOME");
    unsetenv("ASH_DEBUG");
    clear_agent_stub_env();
    ash_http = ash_http_libcurl;
}

/* ---- dynamic nested instruction discovery ---- */
static int dyn_session_n = 0;

static void
dyn_setup(const char *home, const char *dir)
{
    char sess[64];

    instr_setup(home, dir);
    snprintf(sess, sizeof(sess), "ash-unit-dyn-%d", ++dyn_session_n);
    ash_transcript_set_session(sess);
    unsetenv("ASH_NO_DYNAMIC_INSTRUCTIONS");
    capture_n = 0;
    capture_reply_n = 0;
    memset(capture_replies, 0, sizeof(capture_replies));
    ash_http = capture_http;
}

static void
dyn_run(ash_turn_result_t *r, const char *query, const char *first,
	const char *second, const char *third)
{
    char t[32];

    memset(capture_replies, 0, sizeof(capture_replies));
    snprintf(capture_replies[0], sizeof(capture_replies[0]), "%s", first);
    capture_reply_n = 1;
    if (second) {
	snprintf(capture_replies[1], sizeof(capture_replies[1]), "%s", second);
	capture_reply_n = 2;
    }
    if (third) {
	snprintf(capture_replies[2], sizeof(capture_replies[2]), "%s", third);
	capture_reply_n = 3;
    }
    snprintf(t, sizeof(t), "%d", capture_reply_n);
    setenv("ASH_TURNS", t, 1);
    capture_n = 0;
    memset(r, 0, sizeof(*r));
    ash_agent_turn(query, NULL, r);
}

static int
dyn_msg(const char *body, const char *mark)
{
    int i;
    for (i = 0; i < 40; i++) {
	char p[64], *c;
	snprintf(p, sizeof(p), "messages[%d].content", i);
	c = ash_json_get(body, p);
	if (!c)
	    break;
	if (!mark || strstr(c, mark)) {
	    free(c);
	    return i;
	}
	free(c);
    }
    return -1;
}

static int
dyn_role_user(const char *body, int idx)
{
    char p[64], *r;
    int user;
    snprintf(p, sizeof(p), "messages[%d].role", idx);
    r = ash_json_get(body, p);
    user = r && !strcmp(r, "user");
    free(r);
    return user;
}

static void
dyn_heading(char *out, size_t cap, const char *dir, const char *name)
{
    char p[1200], canon[4096];
    snprintf(p, sizeof(p), "%s/%s", dir, name);
    if (!realpath(p, canon))
	snprintf(canon, sizeof(canon), "%s", p);
    snprintf(out, cap, "Instructions from: %s", canon);
}

static void
test_dynamic_instructions(void)
{
    ash_turn_result_t r;
    char oldcwd[4096], home[1200], root[1200], work[1200], sub[1200];
    char sub2[1200], deep[1200], note[1200], p[1200], q[1200];
    char heading[4200], body[21000], cmd[8192], t[32], *sys, *content;
    const char *b0, *b1;
    int idx, i, n, ok;
    size_t plen;

    if (!getcwd(oldcwd, sizeof(oldcwd)))
	snprintf(oldcwd, sizeof(oldcwd), ".");
    snprintf(home, sizeof(home), "%s/dyn-home", TMP);
    mkdir(home, 0700);

    /* A nested file read injects its ancestor AGENTS.md as a USER element
     * with the exact heading. Static cwd instructions stay in the system
     * element and are not injected a second time. */
    snprintf(root, sizeof(root), "%s/dyn-basic", TMP);
    mkdir(root, 0700);
    snprintf(work, sizeof(work), "%s/work", root);
    mkdir(work, 0700);
    snprintf(sub, sizeof(sub), "%s/sub", work);
    mkdir(sub, 0700);
    snprintf(deep, sizeof(deep), "%s/deep", sub);
    mkdir(deep, 0700);
    snprintf(note, sizeof(note), "%s/note.txt", deep);
    write_file(note, "nested note\n");
    instr_put(sub, "AGENTS.md", "DYN-AGENTS-MARK: nested.\n");
    instr_put(work, "AGENTS.md", "DYN-CWD-MARK: static.\n");
    dyn_setup(home, work);
    dyn_run(&r, "dyn basic",
	    "reply: reading the nested file\npropose: cat sub/deep/note.txt",
	    "reply: checking again\npropose: wc -l sub/deep/note.txt",
	    "reply: done\ndone");
    CHECK(capture_n == 3 && strstr(r.reply, "reason=done") != NULL,
	  "dyn: a nested file turn finishes after the scripted done");
    b0 = capture_bodies[0];
    b1 = capture_bodies[1];
    CHECK(b0 && !strstr(b0, "DYN-AGENTS-MARK") && strstr(b0, "DYN-CWD-MARK"),
	  "dyn: before the command only static cwd instructions are present");
    dyn_heading(heading, sizeof(heading), sub, "AGENTS.md");
    idx = dyn_msg(b1, "DYN-AGENTS-MARK");
    CHECK(idx > 0 && dyn_role_user(b1, idx),
	  "dyn: ancestor AGENTS.md is appended as a USER element");
    {
	char path[64];
	snprintf(path, sizeof(path), "messages[%d].content", idx);
	content = ash_json_get(b1, path);
    }
    CHECK(content && !strncmp(content, heading, strlen(heading)) &&
	  content[strlen(heading)] == '\n',
	  "dyn: the element starts with the exact Instructions from: heading");
    free(content);
    CHECK(count_str(b1, "DYN-CWD-MARK") == 1,
	  "dyn: cwd-level instructions are not re-injected");
    CHECK(count_str(capture_bodies[2], "DYN-AGENTS-MARK") == 1 &&
	  count_str(capture_bodies[2], heading) == 1,
	  "dyn: a second turn does not duplicate the same file");

    /* One file per directory: CLAUDE.md only when AGENTS.md is absent, and
     * AGENTS.override.md wins over both. An already injected first choice does
     * not hide a later name in the same directory. */
    snprintf(root, sizeof(root), "%s/dyn-prec", TMP);
    mkdir(root, 0700);
    snprintf(work, sizeof(work), "%s/work", root);
    mkdir(work, 0700);
    snprintf(sub, sizeof(sub), "%s/sub", work);
    mkdir(sub, 0700);
    snprintf(deep, sizeof(deep), "%s/deep", sub);
    mkdir(deep, 0700);
    snprintf(note, sizeof(note), "%s/note.txt", deep);
    write_file(note, "precedence note\n");
    instr_put(sub, "AGENTS.md", "DYN-PREC-AGENTS-MARK\n");
    instr_put(sub, "CLAUDE.md", "DYN-PREC-CLAUDE-MARK\n");
    dyn_setup(home, work);
    dyn_run(&r, "dyn precedence",
	    "reply: reading\npropose: cat sub/deep/note.txt",
	    "reply: done\ndone", NULL);
    CHECK(strstr(capture_bodies[1], "DYN-PREC-AGENTS-MARK") &&
	  !strstr(capture_bodies[1], "DYN-PREC-CLAUDE-MARK"),
	  "dyn: AGENTS.md suppresses CLAUDE.md in the same nested directory");
    instr_rm(sub, "AGENTS.md");
    dyn_setup(home, work);
    dyn_run(&r, "dyn claude fallback",
	    "reply: reading\npropose: cat sub/deep/note.txt",
	    "reply: done\ndone", NULL);
    CHECK(strstr(capture_bodies[1], "DYN-PREC-CLAUDE-MARK") &&
	  !strstr(capture_bodies[1], "DYN-PREC-AGENTS-MARK"),
	  "dyn: CLAUDE.md is used only when AGENTS.md is absent");
    instr_put(sub, "AGENTS.override.md", "DYN-PREC-OVERRIDE-MARK\n");
    dyn_setup(home, work);
    dyn_run(&r, "dyn override",
	    "reply: reading\npropose: cat sub/deep/note.txt",
	    "reply: done\ndone", NULL);
    CHECK(strstr(capture_bodies[1], "DYN-PREC-OVERRIDE-MARK") &&
	  !strstr(capture_bodies[1], "DYN-PREC-CLAUDE-MARK"),
	  "dyn: AGENTS.override.md wins in the same nested directory");
    snprintf(sub2, sizeof(sub2), "%s/sub2", work);
    mkdir(sub2, 0700);
    snprintf(deep, sizeof(deep), "%s/deep", sub2);
    mkdir(deep, 0700);
    snprintf(note, sizeof(note), "%s/note.txt", deep);
    write_file(note, "second note\n");
    instr_put(sub2, "AGENTS.md", "DYN-PREC-FIRST-MARK\n");
    dyn_setup(home, work);
    dyn_run(&r, "dyn first choice",
	    "reply: reading\npropose: cat sub2/deep/note.txt",
	    "reply: done\ndone", NULL);
    CHECK(strstr(capture_bodies[1], "DYN-PREC-FIRST-MARK"),
	  "dyn: a fresh AGENTS.md in a new nested directory loads");
    instr_put(sub2, "CLAUDE.md", "DYN-PREC-NEXT-MARK\n");
    dyn_setup(home, work);
    dyn_run(&r, "dyn skip injected choice",
	    "reply: reading\npropose: cat sub2/deep/note.txt",
	    "reply: done\ndone", NULL);
    CHECK(strstr(capture_bodies[1], "DYN-PREC-NEXT-MARK") &&
	  count_str(capture_bodies[1], "DYN-PREC-FIRST-MARK") == 0,
	  "dyn: an already injected first choice falls through to CLAUDE.md");

    /* Empty files and blocked component paths are skipped, discovery keeps
     * walking and a later valid file in an ancestor still loads. */
    snprintf(root, sizeof(root), "%s/dyn-skip", TMP);
    mkdir(root, 0700);
    snprintf(work, sizeof(work), "%s/work", root);
    mkdir(work, 0700);
    snprintf(sub, sizeof(sub), "%s/sub", work);
    mkdir(sub, 0700);
    snprintf(q, sizeof(q), "%s/node_modules", sub);
    mkdir(q, 0700);
    snprintf(deep, sizeof(deep), "%s/deep", q);
    mkdir(deep, 0700);
    snprintf(note, sizeof(note), "%s/note.txt", deep);
    write_file(note, "blocked note\n");
    instr_put(q, "AGENTS.md", "DYN-BLOCKED-MARK\n");
    instr_put(sub, "CLAUDE.md", "DYN-AFTER-BLOCK-MARK\n");
    dyn_setup(home, work);
    dyn_run(&r, "dyn blocked",
	    "reply: reading\npropose: cat sub/node_modules/deep/note.txt",
	    "reply: done\ndone", NULL);
    CHECK(!strstr(capture_bodies[1], "DYN-BLOCKED-MARK") &&
	  strstr(capture_bodies[1], "DYN-AFTER-BLOCK-MARK"),
	  "dyn: blocked component files are skipped and ancestors still load");
    snprintf(sub2, sizeof(sub2), "%s/sub2", work);
    mkdir(sub2, 0700);
    snprintf(deep, sizeof(deep), "%s/deep", sub2);
    mkdir(deep, 0700);
    snprintf(note, sizeof(note), "%s/note.txt", deep);
    write_file(note, "empty note\n");
    instr_put(sub2, "AGENTS.md", "");
    instr_put(sub2, "CLAUDE.md", "DYN-EMPTY-MARK\n");
    dyn_setup(home, work);
    dyn_run(&r, "dyn empty",
	    "reply: reading\npropose: cat sub2/deep/note.txt",
	    "reply: done\ndone", NULL);
    CHECK(strstr(capture_bodies[1], "DYN-EMPTY-MARK"),
	  "dyn: an empty first choice is skipped for the next name");

    /* File cap. Nine nested directories, eight files at most, nearest first
     * in command order. */
    snprintf(root, sizeof(root), "%s/dyn-count", TMP);
    mkdir(root, 0700);
    snprintf(work, sizeof(work), "%s/work", root);
    mkdir(work, 0700);
    snprintf(cmd, sizeof(cmd), "reply: reading\npropose: cat");
    for (i = 1; i <= 9; i++) {
	snprintf(p, sizeof(p), "%s/d%d", work, i);
	mkdir(p, 0700);
	snprintf(q, sizeof(q), "%s/note.txt", p);
	write_file(q, "count note\n");
	snprintf(body, sizeof(body), "DYN-COUNT-%d-MARK\n", i);
	instr_put(p, "AGENTS.md", body);
	snprintf(q, sizeof(q), " d%d/note.txt", i);
	strncat(cmd, q, sizeof(cmd) - strlen(cmd) - 1);
    }
    dyn_setup(home, work);
    dyn_run(&r, "dyn count cap", cmd, "reply: done\ndone", NULL);
    CHECK(count_str(capture_bodies[1], "Instructions from:") == 8,
	  "dyn: at most eight nested instruction files load per run");
    CHECK(strstr(capture_bodies[1], "DYN-COUNT-8-MARK") &&
	  !strstr(capture_bodies[1], "DYN-COUNT-9-MARK"),
	  "dyn: files past the count cap are skipped");

    /* Byte cap. One long file is cut at 16384 bytes with the same truncation
     * marker used by static discovery, and the tail never reaches the wire. */
    snprintf(root, sizeof(root), "%s/dyn-bytes", TMP);
    mkdir(root, 0700);
    snprintf(work, sizeof(work), "%s/work", root);
    mkdir(work, 0700);
    snprintf(sub, sizeof(sub), "%s/sub", work);
    mkdir(sub, 0700);
    snprintf(deep, sizeof(deep), "%s/deep", sub);
    mkdir(deep, 0700);
    snprintf(note, sizeof(note), "%s/note.txt", deep);
    write_file(note, "byte note\n");
    memset(body, 'B', 20000);
    memcpy(body + 19990, "DYN-CAP-TAIL", 12);
    body[20002] = '\0';
    instr_put(sub, "AGENTS.md", body);
    dyn_setup(home, work);
    dyn_run(&r, "dyn byte cap",
	    "reply: reading\npropose: cat sub/deep/note.txt",
	    "reply: done\ndone", NULL);
    CHECK(!strstr(capture_bodies[1], "DYN-CAP-TAIL"),
	  "dyn: bytes past the cap never reach the wire");
    idx = dyn_msg(capture_bodies[1], "[ash: instruction text truncated]");
    {
	char path[64];
	snprintf(path, sizeof(path), "messages[%d].content", idx > 0 ? idx : 2);
	content = ash_json_get(capture_bodies[1], path);
    }
    n = 0;
    {
	const char *s;
	for (s = content; s && *s; s++)
	    if (*s == 'B')
		n++;
    }
    CHECK(n == 16384 && content &&
	  strstr(content, "[ash: instruction text truncated]"),
	  "dyn: one file is cut at 16384 bytes and marked");
    free(content);

    /* Opt-outs keep the old bodies byte-stable even with a nested file read. */
    snprintf(root, sizeof(root), "%s/dyn-off", TMP);
    mkdir(root, 0700);
    snprintf(work, sizeof(work), "%s/work", root);
    mkdir(work, 0700);
    snprintf(sub, sizeof(sub), "%s/sub", work);
    mkdir(sub, 0700);
    snprintf(deep, sizeof(deep), "%s/deep", sub);
    mkdir(deep, 0700);
    snprintf(note, sizeof(note), "%s/note.txt", deep);
    write_file(note, "off note\n");
    instr_put(sub, "AGENTS.md", "DYN-OFF-MARK\n");
    dyn_setup(home, work);
    setenv("ASH_NO_DYNAMIC_INSTRUCTIONS", "1", 1);
    dyn_run(&r, "dyn no dynamic",
	    "reply: reading\npropose: cat sub/deep/note.txt",
	    "reply: done\ndone", NULL);
    CHECK(!strstr(capture_bodies[1], "DYN-OFF-MARK"),
	  "dyn: ASH_NO_DYNAMIC_INSTRUCTIONS=1 keeps the old body");
    unsetenv("ASH_NO_DYNAMIC_INSTRUCTIONS");
    dyn_setup(home, work);
    setenv("ASH_NO_INSTRUCTIONS", "1", 1);
    dyn_run(&r, "dyn no instructions",
	    "reply: reading\npropose: cat sub/deep/note.txt",
	    "reply: done\ndone", NULL);
    sys = instr_system();
    CHECK(sys && strstr(sys, "You are ash, the agent inside the owner's zsh.") == sys &&
	  !strstr(sys, "Instructions from:") && !strstr(stub_body, "DYN-OFF-MARK"),
	  "dyn: ASH_NO_INSTRUCTIONS=1 keeps the exact old system element and body");
    free(sys);
    unsetenv("ASH_NO_INSTRUCTIONS");

    /* Text-only commands do not change the cacheable wire prefix. */
    snprintf(work, sizeof(work), "%s/dyn-clean", TMP);
    mkdir(work, 0700);
    dyn_setup(home, work);
    dyn_run(&r, "dyn clean", "reply: checking\npropose: echo DYN-PLAIN-MARK",
	    "reply: done\ndone", NULL);
    b0 = capture_bodies[0];
    b1 = capture_bodies[1];
    {
	const char *a = b0 ? strstr(b0, "\"messages\":[") : NULL;
	const char *c = b1 ? strstr(b1, "\"messages\":[") : NULL;
	const char *end = a ? strstr(a, "],\"reasoning_effort\"") : NULL;
	plen = (a && end) ? (size_t) (end - a) : 0;
	ok = plen > 0 && c && !strncmp(a, c, plen) && c[plen] == ',';
    }
    CHECK(ok, "dyn: text-only wire prefix stays byte-identical across turns");
    CHECK(b1 && !strstr(b1, "Instructions from:"),
	  "dyn: no nested path read means no injected element");

    if (chdir(oldcwd) != 0) { }
    setenv("HOME", TMP, 1);
    unsetenv("ASH_NO_INSTRUCTIONS");
    unsetenv("ASH_NO_DYNAMIC_INSTRUCTIONS");
    unsetenv("ASH_INSTRUCTION_FALLBACKS");
    unsetenv("ASH_INSTRUCTION_ORDER");
    unsetenv("CODEX_HOME");
    unsetenv("ASH_DEBUG");
    snprintf(t, sizeof(t), "1");
    setenv("ASH_TURNS", t, 1);
    clear_agent_stub_env();
    ash_http = ash_http_libcurl;
}

/* ---- context compaction: trigger, protected set, economics, floor ----
 *
 * All cases use the stub HTTP transport, so they also prove that compaction
 * adds no provider call and needs no model, tokenizer or Python interpreter. */
static char cmpt_body_copy[262144];
static char cmpt_block_copy[4096];

static void
cmpt_reset_sink(void)
{
    const char *p = ash_transcript_sink_path();
    if (p && *p)
	unlink(p);
}

static char *
cmpt_text_fields(const char *text)
{
    char *buf = NULL;
    size_t l = 0, c = 0;
    char *e = ash_json_escape(text ? text : "");
    ash_buf_add(&buf, &l, &c, "\"text\":\"%s\"", e);
    free(e);
    return buf;
}

static char *
cmpt_exec_fields(const char *cmd, int ec, const char *out)
{
    char *buf = NULL;
    size_t l = 0, c = 0;
    char *c1 = ash_json_escape(cmd ? cmd : "");
    char *c2 = ash_json_escape(out ? out : "");
    ash_buf_add(&buf, &l, &c,
		"\"command\":\"%s\",\"text\":\"%s\",\"exit_code\":%d,"
		"\"output\":\"%s\",\"acted\":true", c1, c1, ec, c2);
    free(c1); free(c2);
    return buf;
}

/* Seed the sink with complete prior turn groups. Each tool output carries a
 * unique marker and enough repeated bytes to be cheaper to index than keep. */
static void
cmpt_seed_sink(int npairs, int outlen)
{
    char out[9500], q[128], a[128], cmd[256], *f;
    int i, j;
    cmpt_reset_sink();
    for (i = 0; i < npairs; i++) {
	snprintf(q, sizeof(q), "CMPT-Q-%d", i);
	snprintf(a, sizeof(a), "CMPT-A-%d", i);
	snprintf(cmd, sizeof(cmd), "echo CMPT-CMD-%d", i);
	snprintf(out, sizeof(out), "CMPT-OUT-%d-", i);
	for (j = (int) strlen(out); j < outlen && j + 32 < (int) sizeof(out); j++)
	    out[j] = 'x';
	out[j] = '\0';
	f = cmpt_text_fields(q); ash_transcript_agent("agent_query", f); free(f);
	f = cmpt_text_fields(a); ash_transcript_agent("agent_reply", f); free(f);
	f = cmpt_exec_fields(cmd, i % 2, out); ash_transcript_agent("agent_exec", f); free(f);
    }
}

static int
cmpt_extract_block(const char *body, char *dst, size_t cap)
{
    const char *s = strstr(body ? body : "", "[ash compaction gen=");
    const char *e;
    if (!s || !dst || !cap) {
	if (dst && cap) dst[0] = '\0';
	return 0;
    }
    e = strstr(s, "[/ash compaction]\n");
    if (!e)
	e = strstr(s, "[/ash compaction]");
    if (!e) { dst[0] = '\0'; return 0; }
    e += strlen("[/ash compaction]");
    if ((size_t) (e - s) >= cap) { dst[0] = '\0'; return 0; }
    memcpy(dst, s, (size_t) (e - s));
    dst[e - s] = '\0';
    return 1;
}

static const char *
cmpt_agent_log(void)
{
    static char p[600];
    char *d = ash_env("ASH_SESSIONS_DIR");
    snprintf(p, sizeof(p), "%s/%s/transcript.jsonl", d ? d : "",
	     ash_transcript_session());
    free(d);
    return p;
}

/* The agent log carries full 4 KB prior outputs in earlier events, so the
 * generic read_file() helper's 64 KB buffer truncates before the audit lines. */
static char *
cmpt_read_log(void)
{
    static char buf[262144];
    FILE *f = fopen(cmpt_agent_log(), "r");
    size_t n;
    if (!f) return NULL;
    n = fread(buf, 1, sizeof(buf) - 1, f);
    fclose(f);
    buf[n] = '\0';
    return buf;
}

static void
cmpt_stub_env(const char *chars, const char *keep)
{
    set_agent_stub_env(1);
    setenv("ASH_COMPACT_CHARS", chars, 1);
    setenv("ASH_COMPACT_KEEP_TURNS", keep, 1);
    setenv("ASH_NO_INSTRUCTIONS", "1", 1);
    ash_http = stub_http;
    snprintf(stub_response, sizeof(stub_response),
	     "{\"choices\":[{\"message\":{\"content\":\"reply: CMPT-DONE\\ndone\"}}]}");
}

static void
cmpt_stub_cleanup(void)
{
    unsetenv("ASH_COMPACT_CHARS");
    unsetenv("ASH_COMPACT_KEEP_TURNS");
    unsetenv("ASH_NO_INSTRUCTIONS");
    ash_http = ash_http_libcurl;
    clear_agent_stub_env();
}

static void
test_compaction(void)
{
    ash_config_t c;
    ash_turn_result_t r;
    char rcfile[600], *agentlog, *dd = NULL, fetched[2048];
    int calls, i, ok;
    static const char qsmall[] = "CMPT-QUERY-MARK";
    char *qlong;

    /* 1. Config keys: rc values, env precedence, bounds and explicit off. */
    snprintf(rcfile, sizeof(rcfile), "%s/cmpt-ashrc", TMP);
    write_file(rcfile,
	       "ash_provider \"openai\"\n"
	       "ash_base_url \"http://stub/v1\"\n"
	       "ash_compact_chars 5000\n"
	       "ash_compact_keep_turns 4\n"
	       "ash_key \"CMPT-SECRET\"\n");
    setenv("ASH_RC", rcfile, 1);
    CHECK(ash_config_load(&c) == 0 && c.compact_chars == 5000 &&
	  c.compact_keep_turns == 4,
	  "compact config: both keys parse from .ashrc");
    setenv("ASH_COMPACT_CHARS", "7000", 1);
    setenv("ASH_COMPACT_KEEP_TURNS", "6", 1);
    CHECK(ash_config_load(&c) == 0 && c.compact_chars == 7000 &&
	  c.compact_keep_turns == 6,
	  "compact config: ASH_* overrides .ashrc");
    setenv("ASH_COMPACT_CHARS", "0", 1);
    CHECK(ash_config_load(&c) == 0 && c.compact_chars == 0,
	  "compact config: explicit 0 turns compaction off");
    setenv("ASH_COMPACT_CHARS", "-5", 1);
    CHECK(ash_config_load(&c) == 0 && c.compact_chars == ASH_COMPACT_MIN_CHARS,
	  "compact config: out of range chars clamps low");
    setenv("ASH_COMPACT_KEEP_TURNS", "99", 1);
    CHECK(ash_config_load(&c) == 0 &&
	  c.compact_keep_turns == ASH_COMPACT_KEEP_MAX,
	  "compact config: keep turns clamps to 8");
    CHECK(!strstr(c.err, "CMPT-SECRET"),
	  "compact config: errors still carry no secret");
    unsetenv("ASH_COMPACT_CHARS");
    unsetenv("ASH_COMPACT_KEEP_TURNS");
    unsetenv("ASH_RC");

    /* 2. Trigger, protected set, economics, pointer and counts. */
    cmpt_seed_sink(30, 4000);
    cmpt_stub_env("3000", "2");
    calls = stub_calls;
    memset(&r, 0, sizeof(r));
    ash_agent_turn(qsmall, NULL, &r);
    CHECK(stub_calls == calls + 1,
	  "compact: one provider call, no estimator or fetch call added");
    CHECK(ash_compact_last_chars_before() > 3000 &&
	  ash_compact_last_chars_after() <= ash_compact_last_chars_before(),
	  "compact: before/after measured with the element_size walk");
    snprintf(cmpt_body_copy, sizeof(cmpt_body_copy), "%s", stub_body);
    CHECK(cmpt_extract_block(cmpt_body_copy, cmpt_block_copy,
			      sizeof(cmpt_block_copy)),
	  "compact: one structural block reaches the provider body");
    CHECK(strstr(stub_body, "[ash compaction gen=1]") &&
	  strstr(stub_body, "[/ash compaction]") &&
	  strstr(stub_body, "kept:") && strstr(stub_body, "reduced:") &&
	  strstr(stub_body, "folded:"),
	  "compact: block has marker, counts and closing tag");
    CHECK(strstr(stub_body, "Shell transcript DATA") &&
	  strstr(stub_body, qsmall) &&
	  strstr(stub_body, "CMPT-CMD-29") && strstr(stub_body, "exit_code:"),
	  "compact: guard, current query, command bytes and exit codes survive");
    CHECK(strstr(stub_body, "history: fc -ln <event> <event> | cut -c1-256"),
	  "compact: one-event shell history fallback is bounded to 256 chars");
    /* stub_body is the serialized JSON, so quotes and newlines are escaped. */
    CHECK(strstr(stub_body, "path: /") &&
	  strstr(stub_body, "fetch: dd if=\\\"") &&
	  strstr(stub_body, "bs=1 skip=") &&
	  strstr(stub_body, "count=") &&
	  strstr(stub_body, "status=none") &&
	  strstr(stub_body, "pointer: r="),
	  "compact: absolute path, bounded dd fetch and r= pointer are literal");
    CHECK(strstr(stub_body, "current query is authoritative") &&
	  !strstr(stub_body, "context-over-limit") &&
	  !strstr(stub_body, "succeeded"),
	  "compact: rule line present, no new stop reason or outcome claim");
    /* No 4000-char raw body survives; only bounded windows or a pointer. */
    {
	char raw[4100], *f;
	int j;
	snprintf(raw, sizeof(raw), "CMPT-OUT-0-");
	for (j = (int) strlen(raw); j < 4000; j++)
	    raw[j] = 'x';
	raw[4000] = '\0';
	f = raw;
	CHECK(!strstr(stub_body, f),
	      "compact: raw prior output body is dropped from context");
    }
    agentlog = cmpt_read_log();
    CHECK(agentlog && strstr(agentlog, "\"kind\":\"compaction_applied\"") &&
	  strstr(agentlog, "\"chars_before\":") &&
	  strstr(agentlog, "\"chars_after\":") &&
	  strstr(agentlog, "\"reduced_outputs\":") &&
	  strstr(agentlog, "\"folded_pairs\":") && strstr(agentlog, "\"gen\":1"),
	  "compact audit: compaction_applied carries gen, before/after and counts");
    {
	const char *ap = agentlog ? strstr(agentlog, "\"kind\":\"compaction_applied\"") : NULL;
	char apbuf[700];
	if (ap) {
	    const char *apend = strchr(ap, '\n');
	    size_t n = apend ? (size_t) (apend - ap) : strlen(ap);
	    if (n >= sizeof(apbuf)) n = sizeof(apbuf) - 1;
	    memcpy(apbuf, ap, n);
	    apbuf[n] = '\0';
	} else
	    apbuf[0] = '\0';
	CHECK(ap && strlen(apbuf) < 600 && !strstr(apbuf, "CMPT-OUT-0-xxx"),
	      "compact audit: the event carries counts, no dropped output body");
    }

    /* 3. The literal fetch line is bounded and lands inside the sink. The
     * block copy came from JSON, so unescape quotes and newlines first. */
    {
	char flat[8192], line[1400];
	const char *s = cmpt_block_copy, *p;
	char *d = flat;
	while (*s) {
	    if (*s == '\\' && s[1] == '"') { *d++ = '"'; s += 2; }
	    else if (*s == '\\' && s[1] == 'n') { *d++ = '\n'; s += 2; }
	    else *d++ = *s++;
	}
	*d = '\0';
	p = strstr(flat, "fetch: ");
	if (p) {
	    const char *e = strchr(p, '\n');
	    if (!e) e = p + strlen(p);
	    snprintf(line, sizeof(line), "%.*s", (int) (e - p - 7), p + 7);
	    dd = ash_strdup(line);
	} else
	    line[0] = '\0';
	ok = dd && ash_run_command(dd, fetched, sizeof(fetched), 5) == 0 &&
	     strlen(fetched) > 0 && strlen(fetched) <= ASH_COMPACT_FETCH_MAX &&
	     strstr(fetched, "CMPT-OUT");
	CHECK(ok, "compact pointer: one dd fetch returns at most 1024 bytes");
	{
	    char ptr[256], *cs, *ce;
	    long long fskip = 0, fcount = 0, poff, pbytes;
	    const char *q = strstr(flat, "pointer: r=");
	    if (q && dd) {
		snprintf(ptr, sizeof(ptr), "%s", q + strlen("pointer: "));
		if ((cs = strstr(dd, "skip=")) &&
		    (ce = strchr(cs + 5, ' '))) {
		    fskip = strtoll(cs + 5, NULL, 10);
		    (void) ce;
		}
		if ((cs = strstr(dd, "count=")) &&
		    (ce = strchr(cs + 6, ' '))) {
		    fcount = strtoll(cs + 6, NULL, 10);
		    (void) ce;
		}
		if (sscanf(ptr, "r=%*[^:]:%*d:%lld:%lld", &poff, &pbytes) != 2) {
		    poff = -1; pbytes = -1;
		}
		CHECK(fskip == poff &&
		      fcount == (pbytes > ASH_COMPACT_FETCH_MAX ?
				 ASH_COMPACT_FETCH_MAX : pbytes),
		      "compact pointer: dd skip equals pointer offset and count is min(field,1024)");
	    } else {
		CHECK(0, "compact pointer: dd skip equals pointer offset and count is min(field,1024)");
	    }
	}
	free(dd);
    }

    /* 4. Deterministic replay: same sink and config, byte-identical block. */
    {
	char first[4096];
	snprintf(first, sizeof(first), "%s", cmpt_block_copy);
	cmpt_seed_sink(30, 4000);
	memset(&r, 0, sizeof(r));
	ash_agent_turn(qsmall, NULL, &r);
	CHECK(cmpt_extract_block(stub_body, cmpt_block_copy,
				  sizeof(cmpt_block_copy)) &&
	      !strcmp(first, cmpt_block_copy),
	      "compact replay: same transcript and config give the same block bytes");
    }

    /* 5. Keep-if-cheaper and folding of old query/reply pairs. */
    {
	char *f;
	cmpt_reset_sink();
	f = cmpt_text_fields("CMPT-SMALL-Q"); ash_transcript_agent("agent_query", f); free(f);
	f = cmpt_text_fields("CMPT-SMALL-A"); ash_transcript_agent("agent_reply", f); free(f);
	f = cmpt_exec_fields("echo SHORT", 0, "SHORT");
	ash_transcript_agent("agent_exec", f); free(f);
	for (i = 0; i < 12; i++) {
	    char q[400], a[400], cmd[160], out[2100];
	    int j;
	    snprintf(q, sizeof(q), "CMPT-FOLD-Q-%d-", i);
	    for (j = (int) strlen(q); j < 300 && j < 399; j++) q[j] = 'q';
	    q[j] = '\0';
	    snprintf(a, sizeof(a), "CMPT-FOLD-A-%d-", i);
	    for (j = (int) strlen(a); j < 300 && j < 399; j++) a[j] = 'a';
	    a[j] = '\0';
	    snprintf(cmd, sizeof(cmd), "echo CMPT-FOLD-CMD-%d", i);
	    snprintf(out, sizeof(out), "CMPT-FOLD-OUT-%d", i);
	    for (j = (int) strlen(out); j < 2000; j++) out[j] = 'y';
	    out[2000] = '\0';
	    f = cmpt_text_fields(q); ash_transcript_agent("agent_query", f); free(f);
	    f = cmpt_text_fields(a); ash_transcript_agent("agent_reply", f); free(f);
	    f = cmpt_exec_fields(cmd, 0, out); ash_transcript_agent("agent_exec", f); free(f);
	}
	cmpt_stub_env("3000", "2");
	memset(&r, 0, sizeof(r));
	ash_agent_turn(qsmall, NULL, &r);
	CHECK(strstr(stub_body, "q: CMPT-FOLD-Q-") &&
	      strstr(stub_body, "-> a: CMPT-FOLD-A-") &&
	      strstr(stub_body, "pointer: r="),
	      "compact folding: old pairs fold to bounded one-line r= entries");
	CHECK(strstr(stub_body, "SHORT") &&
	      strstr(stub_body, "echo SHORT"),
	      "compact keep-if-cheaper: a cheaper raw body stays verbatim");
	cmpt_stub_cleanup();
    }

    /* 6. Floor binds: emit compaction_floor and still complete the turn. */
    {
	qlong = (char *) malloc(6000);
	if (qlong) {
	    memset(qlong, 'Q', 5000);
	    qlong[5000] = '\0';
	    cmpt_seed_sink(6, 2000);
	    cmpt_stub_env("1000", "2");
	    calls = stub_calls;
	    memset(&r, 0, sizeof(r));
	    ash_agent_turn(qlong, NULL, &r);
	    agentlog = cmpt_read_log();
	    CHECK(stub_calls == calls + 1 && r.rc == 0 &&
		  strstr(r.reply, "CMPT-DONE"),
		  "compact floor: turn still completes with no new stop reason");
	    CHECK(agentlog && strstr(agentlog, "\"kind\":\"compaction_floor\"") &&
		  strstr(agentlog, "\"chars_before\":") &&
		  strstr(agentlog, "\"chars_after\":") &&
		  strstr(agentlog, "\"floor\":"),
		  "compact floor: event records measured before/after and floor");
	    free(qlong);
	}
	cmpt_stub_cleanup();
    }

    /* 7. Compaction off keeps today's wire bytes byte-identical. */
    {
	char off_body[262144];
	cmpt_seed_sink(12, 3000);
	cmpt_stub_env("0", "2");
	calls = stub_calls;
	memset(&r, 0, sizeof(r));
	ash_agent_turn(qsmall, NULL, &r);
	CHECK(stub_calls == calls + 1 && !strstr(stub_body, "[ash compaction"),
	      "compact off: one call and no block");
	snprintf(off_body, sizeof(off_body), "%s", stub_body);
	cmpt_seed_sink(12, 3000);
	cmpt_stub_env("0", "2");
	memset(&r, 0, sizeof(r));
	ash_agent_turn(qsmall, NULL, &r);
	CHECK(!strcmp(off_body, stub_body),
	      "compact off: wire body is byte-identical to today's behavior");
	cmpt_stub_cleanup();
    }

    cmpt_stub_cleanup();
}

int
main(int argc, char **argv)
{
    char sink[600], sess[600];
    (void) argc; (void) argv;
    snprintf(TMP, sizeof(TMP), "/tmp/opencode/ash-unit.%d", (int) getpid());
    mkdir(TMP, 0700);
    snprintf(sink, sizeof(sink), "%s/sink", TMP);
    snprintf(sess, sizeof(sess), "%s/sessions", TMP);
    mkdir(sink, 0700); mkdir(sess, 0700);
    setenv("ASH_TRANSCRIPT_DIR", sink, 1);
    setenv("ASH_SESSIONS_DIR", sess, 1);
    setenv("ASH_SESSION", "ash-unit", 1);
    setenv("ASH_SESSION_SHARED", "1", 1);
    setenv("HOME", TMP, 1);
    ash_transcript_init();

    test_real_text_survives();
    test_config();
    test_no_policy_and_no_keywords();
    test_provider_framing();
    test_router();
    test_byte_exact_and_display();
    test_batched_command_display();
    test_intermediate_replies();
    test_streaming_order();
    test_streaming_no_duplicates();
    test_streaming_debug();
    test_reply_display_cleanup();
    test_text_hygiene_and_grounding();
    test_grounding_and_no_secret();
    test_fix_and_rerun();
    test_lazy_transcript_dirs();
    test_messages_array();
    test_command_output_in_transcript();
    test_make_red_reaches_array();
    test_prior_history_chronological();
    test_agent_byte_stable_prefix();
    test_final_pass();
    test_unlimited_turns_past_eight();
    test_exec_hook();
    test_capture_classify_and_bounds();
    test_capture_memfd_and_nesting();
    test_capture_replay_full();
    test_wire_role_sequences();
    test_attachment_parse_and_bounds();
    test_agent_attachment_integration();
    test_multimodal_wire_shapes();
    test_provider_retry();
    test_protocol_hardening();
    test_untagged_provider_text();
    test_provider_recovery_success();
    test_provider_recovery_exhausted();
    test_bounded_context_with_images();
    test_foreground_long_command();
    test_standing_instructions();
    test_dynamic_instructions();
    test_compaction();

    printf("\nASH_UNIT_TESTS checks=%d failures=%d\n", checks, failures);
    return failures ? 1 : 0;
}
