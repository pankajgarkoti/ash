/* ash_unit_test.c - standalone C unit harness for the pure-C ash modules.
 *
 * Compiled with Src/ash_*.c (never ash_native.c, which is zsh-only) and a
 * stub HTTP transport. No network, no Python, no credentials on disk. Run:
 *   make ash-unit-test
 * or: gcc -I Src -o /tmp/opencode/ash_unit_test tools/ash_unit_test.c \
 *       Src/ash_util.c Src/ash_redact.c Src/ash_json.c Src/ash_config.c \
 *       Src/ash_provider.c Src/ash_policy.c Src/ash_transcript.c \
 *       Src/ash_display.c Src/ash_router.c Src/ash_agent.c \
 *       -lcurl -lsqlite3 -lm && /tmp/opencode/ash_unit_test
 *
 * Src/ash_policy.c is still on the link line for build stability but the C
 * loop no longer calls it. There is no policy layer and no keyword policy.
 */
#include "ash_port.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int checks = 0, failures = 0;
#define CHECK(c, m) do { checks++; if (c) { printf("PASS %s\n", (m)); } \
    else { printf("FAIL %s\n", (m)); failures++; } } while (0)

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
static char  stub_body[65536];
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
static int  scripted_n = 0, scripted_i = 0;

static int
scripted_http(const char *url, const char *const *headers, const char *body,
	      int timeout_s, char **out, char *err, size_t errcap)
{
    char *esc, json[16384];
    (void) url; (void) headers; (void) body; (void) timeout_s;
    if (err && errcap)
	err[0] = '\0';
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
static void
test_redact(void)
{
    char *r = ash_clean_and_redact("print smoke-ok password=swordfish");
    CHECK(r && strstr(r, "password=[REDACTED]") && !strstr(r, "swordfish"),
	  "redact: password=[REDACTED], secret gone");
    free(r);
    r = ash_clean_and_redact("Authorization: Bearer abcdefghijklmnop0123456789");
    CHECK(r && strstr(r, "Bearer [REDACTED]") && !strstr(r, "abcdefghijkl"),
	  "redact: bearer token gone");
    free(r);
    r = ash_clean_and_redact("key=AKIA1234567890ABCDEF xoxb-1234567890-abcdef");
    CHECK(r && strstr(r, "[REDACTED_AWS_KEY]") &&
	  strstr(r, "[REDACTED_SLACK_TOKEN]"), "redact: aws/slack tokens");
    free(r);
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
    scripted_n = 2; scripted_i = 0;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("commit this", NULL, &r);
    CHECK(scripted_i == 2,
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
    scripted_n = 1; scripted_i = 0;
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
	CHECK(strstr(r.reply, "> cat") && strstr(r.reply, "more lines") &&
	      !strstr(r.reply, "      gamma") && !strstr(r.reply, "    beta"),
	      "display: multi-line command shown bounded, not a giant block");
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
    scripted_n = 2; scripted_i = 0;
    ash_http = scripted_http;
    memset(&r, 0, sizeof(r));
    ash_agent_turn("fix report.sh and run it again. report the total revenue",
		   NULL, &r);
    CHECK(scripted_i == 2,
	  "fix-and-rerun: completed in 2 turns (bound 4), no extra calls");
    CHECK(strstr(r.reply, "[ash done] turns=2/4 reason=done") != NULL,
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
		 "reply: TOO-LATE\ndone");
	scripted_n = 4; scripted_i = 0;
	memset(&r, 0, sizeof(r));
	ash_agent_turn("In scratch/note.txt, add a line called FOURTH using "
		       "one command, then add a line called FIFTH using a "
		       "second command, then report the line count and stop.",
		       NULL, &r);
	CHECK(scripted_i == 3,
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

    /* Heredoc keeps the bounded single-line summary, no giant block. */
    snprintf(ev[0].command, sizeof(ev[0].command),
	     "cat > /tmp/opencode/ash-unit-hd.txt <<'PYEOF'\n"
	     "  alpha\n    beta\n      gamma\nPYEOF");
    b = ash_display_compose(ev, 1, 0, 1, "done", 1, 1, 1, 0, 0);
    CHECK(b && strstr(b, "> cat") && strstr(b, "more lines") &&
	  !strstr(b, "    beta"),
	  "heredoc: bounded single-line summary kept");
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
	/* Realistic compiler-error lines, not one 24+ token blob: the
	 * conservative redactor would collapse a single long token run. */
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
    CHECK(strstr(stub_body, "command: make") != NULL,
	  "make-red: tool element carries the exact command text");
    CHECK(strstr(stub_body, "exit_code: 2") != NULL,
	  "make-red: tool element carries the exit code");
    CHECK(strstr(stub_body, "fix the ledger build") != NULL,
	  "make-red: query input is a separate user element");
    {
	const char *c = strstr(stub_body, "command: make");
	const char *q = strstr(stub_body, "fix the ledger build");
	CHECK(c && q && c < q,
	      "make-red: command tool element precedes the query (chronological)");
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

/* Regression 4: live-command detection, hard cap and redaction. */
static void
test_capture_classify_and_bounds(void)
{
    char big[12000];
    char *b, *red;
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

    red = ash_clean_and_redact("password=swordfish");
    CHECK(red && !strstr(red, "swordfish") && strstr(red, "[REDACTED]"),
	  "capture: secrets redacted before they reach a transcript");
    free(red);
}

/* Regression 5: valid role sequences on BOTH wires, command output present. */
static void
test_wire_role_sequences(void)
{
    ash_config_t c;
    ash_msg_t msgs[6];
    char *out, err[256];
    int i, roles, bad, alt;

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

    test_redact();
    test_config();
    test_no_policy_and_no_keywords();
    test_provider_framing();
    test_router();
    test_byte_exact_and_display();
    test_batched_command_display();
    test_grounding_and_no_secret();
    test_fix_and_rerun();
    test_lazy_transcript_dirs();
    test_messages_array();
    test_command_output_in_transcript();
    test_make_red_reaches_array();
    test_prior_history_chronological();
    test_agent_byte_stable_prefix();
    test_unlimited_turns_past_eight();
    test_capture_classify_and_bounds();
    test_wire_role_sequences();

    printf("\nASH_UNIT_TESTS checks=%d failures=%d\n", checks, failures);
    return failures ? 1 : 0;
}
