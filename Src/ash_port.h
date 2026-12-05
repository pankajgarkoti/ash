/* ash_port.h - shared contract for the pure-C ash agentic loop.
 *
 * Every module here is plain C11 + libc (plus libcurl and sqlite3 in
 * ash_provider.c). None of them include zsh headers: the only zsh-aware file
 * is ash_native.c, which glues these functions to the builtins and the shell
 * parameter table. That separation is what lets the same sources compile into
 * the standalone unit-test harness under tools/ with a stub HTTP layer.
 *
 * Rules that every module obeys:
 *   - No Python, no host interpreter, no runtime model/weight file reads.
 *   - Secrets live only in ash_config_t.api_key and the Authorization header;
 *     they are never printed, logged, or written to a transcript.
 *   - Text reaching stdout, a transcript or the messages array is carried
 *     verbatim; only explicit output caps bound it. No secret redaction.
 *   - No typographic dashes in user-visible text.
 */
#ifndef ASH_PORT_H
#define ASH_PORT_H

#include <stddef.h>

#define ASH_MAX_TEXT       4096
#define ASH_MAX_QUERY      2000
#define ASH_MAX_FIELD      600
#define ASH_MAX_OUTPUT     20000
/* Turns are unlimited by default (cfg->turns == 0). An explicit ash_turns
 * bound is capped here so a typo cannot run forever. This is a bound on
 * provider calls, not on context or spend: the per-call timeout and the
 * output and prior-session caps below still apply. */
#define ASH_TURNS_HARD_CAP 500
#define ASH_MAX_TURNS      ASH_TURNS_HARD_CAP
#define ASH_PROMPT_MAX_CHARS 12000
#define ASH_MAX_TIMEOUT    600

/* Context compaction. One deterministic check on the assembled message vector
 * before every provider call. The threshold is configurable per model; the
 * other constants are hard bounds, not knobs. O = 194283 chars was the measured
 * assembled vector in the four-agent design debate; T = 3886 is 2 percent of
 * it. The compact block target is about 1900 chars with room for one bounded
 * 1024 byte fetch, so one call stays near 1.5 percent of O. */
#define ASH_COMPACT_DEFAULT_CHARS   100000
#define ASH_COMPACT_MIN_CHARS       1000
#define ASH_COMPACT_MAX_CHARS       4000000
#define ASH_COMPACT_KEEP_DEFAULT    2
#define ASH_COMPACT_KEEP_MIN        1
#define ASH_COMPACT_KEEP_MAX        8
#define ASH_COMPACT_TARGET_CHARS    1900
#define ASH_COMPACT_FETCH_MAX       1024
#define ASH_COMPACT_OUTPUT_WINDOW   256   /* head and tail, each bounded */
#define ASH_COMPACT_FOLD_MAX        120   /* one folded line, quoted */
#define ASH_COMPACT_HISTORY_MAX     256   /* fc -ln ... | cut -c1-256 */

/* Command output TEXT storage (owner 2 Dec, turns fix). Generous per-command
 * budget so a compiler error wall from `make` survives into the prompt; the
 * cap is applied to RAW bytes, exactly like ash_ni.bound(). */
#define ASH_CMD_OUTPUT_CAP   8192   /* chars, per command, stored + replayed */
#define ASH_CMD_OUTPUT_BUF   (ASH_CMD_OUTPUT_CAP + 256)
#define ASH_CMD_LIVE_CAP     256    /* live/streaming commands: marker only  */
#define ASH_MSG_PRIOR_EVENTS 20     /* bounded prior-session seed events     */
#define ASH_MSG_MAX_CONTENT  (ASH_CMD_OUTPUT_CAP + 1024)

/* Attachment bounds (owner 2 Dec, multimodal brief). Decoded bytes are
 * capped BEFORE base64, so one image can never overflow the transcript or
 * the bounded prior-context window. 64 KiB decoded becomes ~87 KiB base64,
 * comfortably below ASH_PRIOR_MAX_CHARS (131072). */
#define ASH_ATTACH_MAX_BYTES  65536
#define ASH_ATTACH_MAX_PATHS  16
#define ASH_MSG_MAX_MEDIA     8

/* ------------------------------------------------------------------ */
/* ash_util.c - small, allocation-owning helpers (caller frees).        */
/* ------------------------------------------------------------------ */
char  *ash_strdup(const char *s);
char  *ash_strndup(const char *s, size_t n);
char  *ash_json_escape(const char *s);        /* value escaped, no quotes */
char  *ash_one_line(const char *s);           /* \r\n,\r,\n,\ -> \\n,\\ */
char  *ash_unline(const char *s);             /* inverse for run/show     */
char  *ash_plain_text(const char *s);         /* typographic dashes -> ,  */
char  *ash_clean_display_reply(const char *s); /* strip leaked tags, view only */
char  *ash_clean_display_text(const char *s); /* same hygiene for action bodies */
int    ash_harness_open(const char *s);       /* harness reasoning opening tag */
int    ash_harness_close(const char *s);      /* harness reasoning closing tag */
int    ash_is_stock_non_answer(const char *s); /* folded no-command stock line */
char  *ash_reply_key(const char *s);          /* folded dedupe key        */
void   ash_buf_add(char **buf, size_t *len, size_t *cap, const char *fmt, ...);
char  *ash_now_iso(char *out, size_t cap);    /* ISO8601 milliseconds    */
long long ash_now_ms(void);
int    ash_env_on(const char *name);
char  *ash_env(const char *name);             /* malloc'd getenv copy    */
double ash_round3(double x);                  /* Python-style round(x,3) */
int    ash_atoi_bounded(const char *s, int lo, int hi, int dflt);
/* Run one admitted command in the foreground. Returns the exit code, or -1
 * on spawn failure. stdout+stderr land in out, bounded by the caller's cap.
 *
 * In the zsh binary the zsh glue installs an in-process executor hook, so a
 * proposed `cd` / `export` / alias / option changes the REAL shell the owner
 * is sitting in. Without that hook (the standalone C unit harness) the
 * portable /bin/sh -c fallback is used, with a hard timeout. */
typedef int (*ash_exec_hook_fn)(const char *cmd, char *out, size_t cap,
				int timeout_s);
void   ash_set_exec_hook(ash_exec_hook_fn fn);
int    ash_run_command(const char *cmd, char *out, size_t cap, int timeout_s);

/* ------------------------------------------------------------------ */
/* Append-only provider transcript (owner 2 Dec, turns fix).            */
/*                                                                      */
/* The provider request carries an ordered `messages` ARRAY. One system  */
/* element, then one element per turn in order. Elements are appended    */
/* only: an earlier element is NEVER rewritten or re-rendered, so its    */
/* serialized bytes are a stable prefix and provider input caching hits.  */
/* ------------------------------------------------------------------ */
typedef struct {
    char  role[16];       /* system | user | assistant                  */
    char *content;        /* owned, stored verbatim, never mutated     */
} ash_message_t;

typedef struct {
    ash_message_t *items;
    int  n, cap;
} ash_messages_t;

void ash_messages_init(ash_messages_t *m);
int  ash_messages_add(ash_messages_t *m, const char *role,
		      const char *content);
void ash_messages_free(ash_messages_t *m);

/* ------------------------------------------------------------------ */
/* Plain command output capture (Src/ash_util.c). Pure libc, so the C    */
/* unit harness can test classification and bounding without zsh.       */
/* ------------------------------------------------------------------ */
enum { ASH_CAP_PLAIN = 0, ASH_CAP_LIVE = 1, ASH_CAP_INTERACTIVE = 2 };

/* Classify by first program token plus follow/interactive tables.      */
int   ash_capture_classify(const char *cmd);
/* Bound raw text to ASH_CMD_OUTPUT_CAP, appending an explicit marker.  */
char *ash_capture_bound(const char *raw, int *truncated);
/* Redirect fd 1/2 to bounded temp files for one plain command; replay  */
/* the raw bytes at end(). Return the ASH_CAP_* class actually used.     */
int   ash_capture_begin(const char *cmd);
int   ash_capture_end(char *out, size_t cap);
/* Disarm an outstanding capture before zsh replaces the process via exec,
 * so the new process inherits fd 1/2 on the owner's terminal. */
void  ash_capture_release(void);
/* Display marker for an opaque class, or NULL for plain commands. */
const char *ash_capture_marker(int mode);
/* Bounded raw capture read from an anonymous memfd (malloc'd). */
char  *ash_capture_read(int fd, size_t *len);
/* Owner's saved stdout fd while a capture is installed, else -1. */
int    ash_capture_owner_out(void);
/* True while a plain-command capture start hook is engaged and its end
 * hook is owed. Live/interactive commands never engage capture. */
int   ash_capture_active(void);

/* ------------------------------------------------------------------ */
/* No redactor: agent and transcript text is carried as real bytes.   */
/* ------------------------------------------------------------------ */

/* ------------------------------------------------------------------ */
/* ash_json.c - extraction helpers on the vendored jsmn tokenizer.     */
/* ------------------------------------------------------------------ */
char  *ash_json_unescape(const char *src, size_t len); /* malloc'd */
/* path grammar: "key.sub[0].leaf"; returns malloc'd string or NULL.   */
char  *ash_json_get(const char *json, const char *path);
/* Join every "text" of a content array (OpenAI multi-part messages).   */
char  *ash_json_content_array(const char *json, const char *path);
/* True when path resolves to a JSON array token.                         */
int    ash_json_is_array(const char *json, const char *path);

/* ------------------------------------------------------------------ */
/* ash_config.c - .ashrc parsing, provider presets, env precedence.    */
/* ------------------------------------------------------------------ */
enum { ASH_WIRE_OPENAI = 0, ASH_WIRE_ANTHROPIC = 1 };

typedef struct {
    char  provider[64];       /* canonical preset name                  */
    char  model[128];         /* wire model id (e.g. hy4-flash)         */
    char  model_spec[160];    /* original spec, kept for transcript     */
    char  effort[32];         /* reasoning effort / variant             */
    char  base_url[256];      /* OpenAI-compatible or Anthropic base    */
    char  api_key_env[64];    /* env var NAME holding the key           */
    char  api_key[512];       /* resolved secret, NEVER printed         */
    char  key_file[256];      /* 0600-checked file with the key         */
    int   wire;               /* ASH_WIRE_*                             */
    int   turns;              /* 0 = unlimited, 1..ASH_TURNS_HARD_CAP   */
    int   level;              /* 0..3 (L0..L3)                          */
    int   debug;
    int   offline;            /* ASH_OFFLINE: refuse remote calls       */
    int   timeout;            /* per-call seconds                        */
    int   compact_chars;      /* assembled-vector byte threshold        */
    int   compact_keep_turns; /* newest turn groups kept structurally   */
    char  err[256];           /* error text, never contains a secret    */
} ash_config_t;

int         ash_config_load(ash_config_t *cfg);   /* 0 ok, -1 error    */
const char *ash_config_provider_list(void);       /* for docs/help       */

/* ------------------------------------------------------------------ */
/* ash_provider.c - direct HTTPS, four wire shapes, pluggable HTTP.    */
/* ------------------------------------------------------------------ */
typedef int (*ash_http_fn)(const char *url, const char *const *headers,
			   const char *body, int timeout_s,
			   char **out, char *err, size_t errcap);
extern ash_http_fn ash_http;                     /* default: libcurl */
int  ash_http_libcurl(const char *url, const char *const *headers,
		      const char *body, int timeout_s,
		      char **out, char *err, size_t errcap);
/* An ordered turn in the session history sent to the provider.  The array
 * prefix is byte-stable across turns so provider input caching hits: earlier
 * elements are appended, never rewritten. */
/* One image part on a message. Text-only messages carry no media at all, so
 * their serialized bytes stay exactly what they were before multimodal
 * support landed. */
typedef struct {
    char  mime[64];      /* image/png, image/jpeg, image/gif, image/webp */
    char *data;          /* malloc'd base64, no line breaks, bounded        */
    char  name[256];     /* file name used in the "Attached file:" text     */
} ash_media_t;

typedef struct {
    char  role[16];       /* system | user | assistant | tool */
    char *content;        /* malloc'd real bytes, bounded by explicit caps */
    ash_media_t media[ASH_MSG_MAX_MEDIA];
    int   n_media;        /* 0 means a plain text body, byte-stable */
} ash_msg_t;

void  ash_msg_init(ash_msg_t *m);
void  ash_msg_media_free(ash_msg_t *m);

/* ------------------------------------------------------------------ */
/* ash_attach.c - ASH_ATTACH input, allowlist, bounds, wire parts.      */
/* ------------------------------------------------------------------ */
typedef struct {
    char  kind[24];       /* image | text | directory */
    char  mime[64];       /* allowlisted media type */
    char  name[256];      /* basename or directory path */
    long long bytes;      /* decoded bytes actually read */
    char *b64;            /* malloc'd base64 of decoded bytes, bounded */
} ash_attach_t;

typedef struct {
    ash_attach_t items[ASH_ATTACH_MAX_PATHS];
    int n;
} ash_attach_list_t;

void ash_attach_list_init(ash_attach_list_t *a);
/* Reads ASH_ATTACH (':' separated paths), validates regular readable files
 * or directories, enforces the decoded-byte cap. Returns 0 on success, -1
 * with a clear, secret-free message in err on any rejection. */
int  ash_attach_list_load(ash_attach_list_t *a, char *err, size_t errcap);
void ash_attach_list_free(ash_attach_list_t *a);
/* Append opencode-shaped parts to an existing message: "Attached file:" text
 * plus, for images, a media part. Deduplicates identical payloads. */
int  ash_msg_add_attachment(ash_msg_t *m, const ash_attach_t *att);
/* Structured, bounded record written to sink and agent transcript. */
void ash_transcript_attachment(const ash_attach_t *att);

/* Backwards-compatible two-message wrapper (system + one user text).
 * New code uses ash_provider_call_messages below so the WHOLE ordered
 * transcript array is sent on every turn. */
char *ash_provider_call(const ash_config_t *cfg, const char *system_prompt,
			const char *user_text, char *err, size_t errcap);
/* Send the whole ordered history as a `messages` array.  msgs[0] may be the
 * system message; for Anthropic it is lifted into the top-level `system`
 * field instead.  Both wire shapes supported.  Earlier elements are emitted
 * verbatim on every call, so the serialized prefix is byte-identical across
 * turns and provider-side input caching can hit. */
char *ash_provider_call_messages(const ash_config_t *cfg,
				 const ash_msg_t *msgs, int n,
				 char *err, size_t errcap);
/* Resolve the opencode-go credential at call time (0600 checked).       */
char *ash_opencode_key(char *err, size_t errcap);
/* Resolve a Codex key from ~/.codex/auth.json or OPENAI_API_KEY env.    */
char *ash_codex_key(char *err, size_t errcap);

/* ------------------------------------------------------------------ */
/* Legacy ash_policy.c declarations. The policy layer is dead: the C loop
 * no longer calls it. Kept only because Src/zsh.mdd and the unit harness
 * still compile the file; no keyword or risk classification is applied. */
/* ------------------------------------------------------------------ */
enum { ASH_DEC_ALLOW = 0, ASH_DEC_CONFIRM = 1, ASH_DEC_DENY = 2 };
enum { ASH_RISK_RO = 0, ASH_RISK_STATE = 1,
       ASH_RISK_OUTWARD = 2, ASH_RISK_DESTRUCTIVE = 3 };
enum { ASH_TRG_AUTO = 0, ASH_TRG_SIGIL = 1, ASH_TRG_NL = 2,
       ASH_TRG_FALLBACK = 3, ASH_TRG_REPAIR = 4 };

typedef struct {
    int  decision;
    int  risk;
    int  level;
    int  trigger;
    int  attempt;
    char reason[256];
    char command[ASH_MAX_TEXT];
} ash_decision_t;

int ash_classify_risk(const char *command);
int ash_policy_decide(const char *command, int level, int trigger,
		      int attempt, ash_decision_t *out);
int ash_should_execute(int level, int decision);
const char *ash_risk_name(int risk);
const char *ash_decision_name(int decision);

/* ------------------------------------------------------------------ */
/* ash_transcript.c - JSONL with verbatim text, per-pid sessions, flock. */
/* ------------------------------------------------------------------ */
void        ash_transcript_init(void);
const char *ash_transcript_session(void);
/* zsh glue forces the exact per-pid session name from ash_native.c.        */
void        ash_transcript_set_session(const char *s);
/* Absolute path of the sink JSONL, for bounded prior-context reads.        */
const char *ash_transcript_sink_path(void);
/* Generic: append one already-formed object to sink and/or agent store. */
int  ash_transcript_write(const char *object_json, int to_sink, int to_agent);
/* command_start/command_end, matching ash_sink.py build_event schema.   */
int  ash_transcript_cmd(const char *kind, const char *text,
			int have_exit, int exit_code, long long started_ms);
/* Like ash_transcript_cmd, plus bounded verbatim command output TEXT.
 * Live/streaming commands (tail -f, watch, journalctl -f) are capped hard. */
int  ash_transcript_cmd_output(const char *kind, const char *text,
			int have_exit, int exit_code, long long started_ms,
			const char *output);
/* router_decision: text + nested "router":<decision_json>.              */
int  ash_transcript_router(const char *text, const char *decision_json);
/* agent_* event: caller supplies extra "key":<json> pairs (verbatim).   */
int  ash_transcript_agent(const char *kind, const char *extra_fields);

/* ------------------------------------------------------------------ */
/* ash_router.c - hybrid+cnn inference, all weights in the header.      */
/* ------------------------------------------------------------------ */
/* Returns malloc'd decision JSON: {"label":..,"confidence":..,"via":..} */
char *ash_router_route(const char *text);
char *ash_honest_route(const char *text);
void  ash_router_parts(const char *text, char *label, size_t lcap,
		       double *conf, char *via, size_t vcap);

/* ------------------------------------------------------------------ */
/* ash_display.c - normal/debug composition, deduped, no dashes.       */
/* ------------------------------------------------------------------ */
typedef struct {
    char kind[16];                    /* exec | deny | reply             */
    char command[ASH_MAX_TEXT];
    char output[ASH_MAX_OUTPUT];
    int  exit_code;
    int  status_ok;
    char reason[256];
    char reply[ASH_MAX_OUTPUT];
} ash_disp_event_t;

/* One event rendered to the exact pane bytes compose would show for it.
 * malloc'd, no trailing newline; NULL when the event has nothing to show.
 * Streaming and composition share this so the pane and ASH_REPLY agree. */
char *ash_display_event_block(const ash_disp_event_t *ev, int debug);
/* Dedup set shared by the pane writer and compose. Takes ownership of block:
 * returns 1 when new (caller still owns block), 0 when duplicate (freed). */
int  ash_display_seen_add(char ***seen, int *n, int *cap, char *block);
void ash_display_seen_free(char **seen, int n);
/* Debug audit footer ([ash done] / [ash debug]), malloc'd, no trailing LF. */
char *ash_display_footer(int debug, int turns, const char *reason,
			 int max_turns, int proposals, int executed,
			 int denied, int duplicates);

char *ash_display_compose(ash_disp_event_t *events, int n, int debug,
			  int turns, const char *reason, int max_turns,
			  int proposals, int executed, int denied,
			  int duplicates);

/* ------------------------------------------------------------------ */
/* ash_agent.c - the bounded loop, one provider call per turn.         */
/* ------------------------------------------------------------------ */
typedef struct {
    char reply[ASH_MAX_OUTPUT];       /* composed block -> ASH_REPLY    */
    char exec_status[32];
    char exec_exit[32];
    char exec_command[ASH_MAX_TEXT];
    char exec_output[ASH_MAX_OUTPUT];
    char exec_reason[256];
    int  rc;
} ash_turn_result_t;

/* A turn that ran a tool and said done owes one final-reply provider turn.
 * This bounds those forced passes so a tool-emitting model cannot spin. */
#define ASH_FINAL_PASS_MAX 8

/* A turn that emitted only a stock no-command line owes one grounding pass.
 * Separate budget: a final-reply pass and a grounding pass cannot starve each
 * other, and neither can spin forever. */
#define ASH_GROUNDING_PASS_MAX 4

/* decision_json: router's verdict (or NULL for an explicit '?' sigil).
 * Returns 0 on a completed turn (rc in result), 2 when the gate/level
 * forbids the agent, 3 on provider failure. Never runs Python.          */
int ash_agent_turn(const char *query, const char *decision_json,
		   ash_turn_result_t *result);

/* Streaming variant. The loop calls emit once per display block, at the
 * point the block becomes final (turn boundary, then the final answer), so
 * a command appears on the pane before the next provider call. emit_ctx is
 * passed through untouched. No background work, no changed turn semantics. */
typedef void (*ash_disp_emit_fn)(const char *block, void *emit_ctx);
int ash_agent_turn_stream(const char *query, const char *decision_json,
			  ash_turn_result_t *result,
			  ash_disp_emit_fn emit, void *emit_ctx);

/* ------------------------------------------------------------------ */
/* Context compaction audit hooks (pure C, no provider call).          */
/*                                                                      */
/* ash_compact_measured_chars uses the same element_size() walk as the   */
/* prior selector: content bytes plus full base64 media, no tokenizer.  */
/* The last_* hooks report the most recent pre-call check in this        */
/* process. ash_compact_last_block returns a borrowed static string,      */
/* empty until a block has been emitted. Tests and local HTTP mocks can  */
/* also read the block verbatim from the serialized messages array.      */
/* ------------------------------------------------------------------ */
long long ash_compact_measured_chars(const ash_msg_t *msgs, int n);
long long ash_compact_last_chars_before(void);
long long ash_compact_last_chars_after(void);
const char *ash_compact_last_block(void);

#endif /* ASH_PORT_H */
