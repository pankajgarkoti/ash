/* ash_config.c - the .ashrc contract, provider presets, env precedence.
 *
 * Search order, later overriding earlier: ~/.ashrc, ./.ashrc, ASH_* env.
 * ASH_RC replaces discovery with one file. ASH_USER_RC overrides ~/.ashrc.
 * Nothing in a config is executed; only ash_* lines are recognised.
 * A resolved key lives only in cfg->api_key and never in cfg->err.
 */
#include "ash_port.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>

#define DEFAULT_MODEL_SPEC "opencode-go/hy4-flash#high"
#define DEFAULT_BASE_URL  "https://opencode.ai/inference/go/openai/v1"

typedef struct {
    char provider[64];
    char model[160];
    char base_url[256];
    char api_key_env[64];
    char key[512];
    char turns[32];
    char level[32];
    char debug[32];
    char compact_chars[32];
    char compact_keep_turns[32];
} ash_rc_t;

struct preset {
    const char *name;
    const char *alias;
    const char *base_url;
    int wire;
};

static const struct preset PRESETS[] = {
    { "opencode",  "opencode-go", DEFAULT_BASE_URL, ASH_WIRE_OPENAI },
    { "codex",     NULL, "https://api.openai.com/v1", ASH_WIRE_OPENAI },
    { "openai",    NULL, "https://api.openai.com/v1", ASH_WIRE_OPENAI },
    { "openrouter",NULL, "https://openrouter.ai/api/v1", ASH_WIRE_OPENAI },
    { "groq",      NULL, "https://api.groq.com/openai/v1", ASH_WIRE_OPENAI },
    { "together",  NULL, "https://api.together.xyz/v1", ASH_WIRE_OPENAI },
    { "mistral",   NULL, "https://api.mistral.ai/v1", ASH_WIRE_OPENAI },
    { "deepseek",  NULL, "https://api.deepseek.com/v1", ASH_WIRE_OPENAI },
    { "gemini",    NULL, "https://generativelanguage.googleapis.com/v1beta/openai", ASH_WIRE_OPENAI },
    { "xai",       NULL, "https://api.x.ai/v1", ASH_WIRE_OPENAI },
    { "ollama",    NULL, "http://localhost:11434/v1", ASH_WIRE_OPENAI },
    { "anthropic", NULL, "https://api.anthropic.com/v1", ASH_WIRE_ANTHROPIC },
    { "custom",    NULL, NULL, ASH_WIRE_OPENAI },
    { NULL, NULL, NULL, 0 }
};

const char *
ash_config_provider_list(void)
{
    return "opencode, codex, openai, openrouter, groq, together, mistral, "
	   "deepseek, gemini, xai, ollama, anthropic, custom";
}

static const struct preset *
find_preset(const char *name)
{
    int i;
    if (!name)
	return NULL;
    for (i = 0; PRESETS[i].name; i++) {
	if (!strcasecmp(name, PRESETS[i].name) ||
	    (PRESETS[i].alias && !strcasecmp(name, PRESETS[i].alias)))
	    return &PRESETS[i];
    }
    return NULL;
}

/* Read one .ashrc body into out (last assignment of each key wins). */
static void
parse_rc(const char *text, ash_rc_t *out)
{
    const char *p = text ? text : "";
    char line[1024];

    while (*p) {
	const char *e = strchr(p, '\n');
	size_t n = e ? (size_t) (e - p) : strlen(p);
	char *ln, *q, *key, *val;
	if (n >= sizeof(line))
	    n = sizeof(line) - 1;
	memcpy(line, p, n);
	line[n] = '\0';
	p = e ? e + 1 : p + n;
	/* Trim leading whitespace. */
	ln = line;
	while (*ln == ' ' || *ln == '\t')
	    ln++;
	if (strncasecmp(ln, "ash_", 4) != 0)
	    continue;
	q = ln + 4;
	key = q;
	while (*q && *q != ' ' && *q != '\t')
	    q++;
	if (!*q)
	    continue;
	*q++ = '\0';
	while (*q == ' ' || *q == '\t')
	    q++;
	val = q;
	/* Quoted value: keep everything up to the matching quote. */
	if (*val == '\'' || *val == '"') {
	    char quote = *val++;
	    char *end = strchr(val, quote);
	    if (end)
		*end = '\0';
	} else {
	    /* Bare value is the first whitespace-delimited word; a trailing
	     * '# comment' is dropped. */
	    char *w = val;
	    while (*w && *w != ' ' && *w != '\t' && *w != '#')
		w++;
	    *w = '\0';
	}
	if (!*val)
	    continue;
	if (!strcasecmp(key, "provider"))
	    snprintf(out->provider, sizeof(out->provider), "%s", val);
	else if (!strcasecmp(key, "model"))
	    snprintf(out->model, sizeof(out->model), "%s", val);
	else if (!strcasecmp(key, "base_url"))
	    snprintf(out->base_url, sizeof(out->base_url), "%s", val);
	else if (!strcasecmp(key, "api_key_env"))
	    snprintf(out->api_key_env, sizeof(out->api_key_env), "%s", val);
	else if (!strcasecmp(key, "key") || !strcasecmp(key, "api_key"))
	    snprintf(out->key, sizeof(out->key), "%s", val);
	else if (!strcasecmp(key, "turns"))
	    snprintf(out->turns, sizeof(out->turns), "%s", val);
	else if (!strcasecmp(key, "level"))
	    snprintf(out->level, sizeof(out->level), "%s", val);
	else if (!strcasecmp(key, "debug"))
	    snprintf(out->debug, sizeof(out->debug), "%s", val);
	else if (!strcasecmp(key, "compact_chars"))
	    snprintf(out->compact_chars, sizeof(out->compact_chars), "%s", val);
	else if (!strcasecmp(key, "compact_keep_turns"))
	    snprintf(out->compact_keep_turns, sizeof(out->compact_keep_turns), "%s", val);
    }
}

static void
load_rc_file(const char *path, ash_rc_t *out)
{
    FILE *f = fopen(path, "r");
    char *buf;
    long sz;
    if (!f)
	return;
    fseek(f, 0, SEEK_END);
    sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (sz < 0 || sz > 1 << 20) {
	fclose(f);
	return;
    }
    buf = (char *) malloc((size_t) sz + 1);
    if (!buf) {
	fclose(f);
	return;
    }
    if (fread(buf, 1, (size_t) sz, f) != (size_t) sz)
	buf[0] = '\0';
    else
	buf[sz] = '\0';
    fclose(f);
    parse_rc(buf, out);
    free(buf);
}

static void
rc_discover(ash_rc_t *out)
{
    char *explicit = ash_env("ASH_RC");
    char *userrc = ash_env("ASH_USER_RC");
    char *home = ash_env("HOME");
    char path[512];

    memset(out, 0, sizeof(*out));
    if (explicit && *explicit) {
	load_rc_file(explicit, out);
    } else {
	if (userrc && *userrc)
	    snprintf(path, sizeof(path), "%s", userrc);
	else if (home)
	    snprintf(path, sizeof(path), "%s/.ashrc", home);
	else
	    path[0] = '\0';
	if (path[0])
	    load_rc_file(path, out);
	load_rc_file("./.ashrc", out);
    }
    free(explicit); free(userrc); free(home);
}

/* Expand a leading ~ in a key-file path. */
static char *
expand_home(const char *p)
{
    char *home;
    char *out;
    size_t n;
    if (!p || p[0] != '~' || (p[1] != '/' && p[1] != '\0'))
	return ash_strdup(p ? p : "");
    home = ash_env("HOME");
    if (!home)
	return ash_strdup(p);
    n = strlen(home) + strlen(p + 1) + 1;
    out = (char *) malloc(n);
    if (out)
	snprintf(out, n, "%s%s", home, p + 1);
    free(home);
    return out;
}

/* Read a 0600-checked key file. Never echoes its contents. */
static int
read_key_file(const char *raw, char *out, size_t cap, char *err, size_t errcap)
{
    char *path = expand_home(raw);
    struct stat st;
    FILE *f;
    char line[1024];
    size_t k;

    if (stat(path, &st) != 0) {
	snprintf(err, errcap, "ash key file not readable");
	free(path);
	return -1;
    }
    if (st.st_mode & 0077) {
	snprintf(err, errcap, "ash key file permissions too open "
		 "(mode %o); expected 0600-class", (unsigned) (st.st_mode & 0777));
	free(path);
	return -1;
    }
    f = fopen(path, "r");
    free(path);
    if (!f) {
	snprintf(err, errcap, "ash key file not readable");
	return -1;
    }
    if (!fgets(line, sizeof(line), f)) {
	fclose(f);
	snprintf(err, errcap, "ash key file is empty");
	return -1;
    }
    fclose(f);
    k = strlen(line);
    while (k && (line[k - 1] == '\n' || line[k - 1] == '\r' ||
		 line[k - 1] == ' ' || line[k - 1] == '\t'))
	line[--k] = '\0';
    if (!k) {
	snprintf(err, errcap, "ash key file is empty");
	return -1;
    }
    snprintf(out, cap, "%.*s", (int) (cap - 1), line);
    return 0;
}

/* Decide whether an explicit key value is a literal or a file path. */
static int
resolve_explicit_key(const char *raw, char *out, size_t cap,
		     char *err, size_t errcap)
{
    char *expanded = expand_home(raw);
    struct stat st;
    int looks_path = (raw[0] == '/' || raw[0] == '~' ||
		      strchr(raw, '/') != NULL);
    if (looks_path && expanded && stat(expanded, &st) == 0 &&
	S_ISREG(st.st_mode)) {
	int r = read_key_file(raw, out, cap, err, errcap);
	free(expanded);
	return r;
    }
    free(expanded);
    snprintf(out, cap, "%s", raw);
    return 0;
}

static int
parse_level(const char *s, int dflt)
{
    char buf[16];
    int v;
    if (!s || !*s)
	return dflt;
    snprintf(buf, sizeof(buf), "%s", s);
    if (buf[0] == 'L' || buf[0] == 'l')
	v = atoi(buf + 1);
    else
	v = atoi(buf);
    if (v >= 0 && v <= 3)
	return v;
    return -1;
}

/* Turn bound. Zero means no numeric ceiling: the loop keeps working until
 * done, a provider error, the grounded stop, a duplicate stall or an owner
 * interrupt. A positive value is an OPTIONAL explicit bound; a large typo is
 * capped at ASH_TURNS_HARD_CAP. Absent, empty, "unlimited", "inf" and "0"
 * all mean unlimited. A malformed value falls back to one turn, the smallest
 * explicit bound, so a bad value cannot silently run forever. */
static int
parse_turns(const char *s)
{
    char *end;
    long v;
    if (!s || !*s)
	return 0;
    if (!strcasecmp(s, "unlimited") || !strcasecmp(s, "inf") ||
	!strcasecmp(s, "infinite"))
	return 0;
    errno = 0;
    v = strtol(s, &end, 10);
    while (*end == ' ' || *end == '\t')
	end++;
    if (errno || *end || v < 0)
	return 1;
    if (v == 0)
	return 0;
    if (v > ASH_TURNS_HARD_CAP)
	return ASH_TURNS_HARD_CAP;
    return (int) v;
}

int
ash_config_load(ash_config_t *cfg)
{
    ash_rc_t rc;
    const struct preset *pre;
    char *v;
    char *model_spec;
    char *hash;
    char *slash;

    memset(cfg, 0, sizeof(*cfg));
    cfg->wire = ASH_WIRE_OPENAI;
    cfg->turns = 0;              /* no numeric ceiling unless explicitly set */
    cfg->level = 1;
    cfg->offline = ash_env_on("ASH_OFFLINE");
    cfg->timeout = 60;
    v = ash_env("ASH_AGENT_TIMEOUT");
    if (v && *v) {
	cfg->timeout = ash_atoi_bounded(v, 1, ASH_MAX_TIMEOUT, 60);
	free(v);
    } else {
	free(v);
    }

    rc_discover(&rc);

    /* Provider. */
    v = ash_env("ASH_PROVIDER");
    if (!v || !*v) { free(v); v = ash_env("ASH_PROVIDER_MODE"); }
    if (!v || !*v) { free(v); v = rc.provider[0] ? ash_strdup(rc.provider) : NULL; }
    if (!v || !*v) { free(v); v = ash_strdup("opencode"); }
    pre = find_preset(v);
    if (!pre) {
	snprintf(cfg->err, sizeof(cfg->err),
		 "unknown ash provider %s; expected one of: %s",
		 v, ash_config_provider_list());
	free(v);
	return -1;
    }
    snprintf(cfg->provider, sizeof(cfg->provider), "%s", pre->name);
    free(v);
    cfg->wire = pre->wire;

    /* Base URL: env > .ashrc > preset. */
    v = ash_env("ASH_BASE_URL");
    if (!v || !*v) { free(v); v = rc.base_url[0] ? ash_strdup(rc.base_url) : NULL; }
    if (!v || !*v) {
	free(v);
	if (pre->base_url)
	    v = ash_strdup(pre->base_url);
	else
	    v = NULL;
    }
    if (!v || !*v) {
	snprintf(cfg->err, sizeof(cfg->err),
		 "ash provider %s needs ash_base_url or ASH_BASE_URL",
		 cfg->provider);
	free(v);
	return -1;
    }
    snprintf(cfg->base_url, sizeof(cfg->base_url), "%s", v);
    free(v);
    /* Bounded validation: only http(s) endpoints. */
    if (strncmp(cfg->base_url, "http://", 7) != 0 &&
	strncmp(cfg->base_url, "https://", 8) != 0) {
	snprintf(cfg->err, sizeof(cfg->err),
		 "ash_base_url must start with http:// or https://");
	return -1;
    }
    {
	size_t l = strlen(cfg->base_url);
	while (l && cfg->base_url[l - 1] == '/')
	    cfg->base_url[--l] = '\0';
    }

    /* Model spec: ASH_AGENT_MODEL > .ashrc > default. */
    v = ash_env("ASH_AGENT_MODEL");
    if (!v || !*v) { free(v); v = ash_env("ASH_MODEL"); }
    if (!v || !*v) { free(v); v = rc.model[0] ? ash_strdup(rc.model) : NULL; }
    if (!v || !*v) { free(v); v = ash_strdup(DEFAULT_MODEL_SPEC); }
    snprintf(cfg->model_spec, sizeof(cfg->model_spec), "%s", v);
    model_spec = v;
    snprintf(cfg->effort, sizeof(cfg->effort), "high");
    hash = strchr(model_spec, '#');
    if (hash) {
	*hash = '\0';
	if (hash[1])
	    snprintf(cfg->effort, sizeof(cfg->effort), "%s", hash + 1);
    }
    slash = strrchr(model_spec, '/');
    snprintf(cfg->model, sizeof(cfg->model), "%s",
	     slash ? slash + 1 : model_spec);
    if (!cfg->model[0])
	snprintf(cfg->model, sizeof(cfg->model), "hy4-flash");
    free(model_spec);

    /* Turns. */
    v = ash_env("ASH_TURNS");
    if (!v || !*v) { free(v); v = rc.turns[0] ? ash_strdup(rc.turns) : NULL; }
    cfg->turns = parse_turns(v);
    free(v);

    /* Level. */
    v = ash_env("ASH_LEVEL");
    if (!v || !*v) { free(v); v = rc.level[0] ? ash_strdup(rc.level) : NULL; }
    {
	int lvl = parse_level(v, 1);
	if (lvl < 0) {
	    snprintf(cfg->err, sizeof(cfg->err),
		     "unknown ash level %s; expected L0..L3", v ? v : "");
	    free(v);
	    return -1;
	}
	cfg->level = lvl;
    }
    free(v);

    /* Debug: ASH_DEBUG > ash_debug > off. */
    v = ash_env("ASH_DEBUG");
    if (!v || !*v) { free(v); v = rc.debug[0] ? ash_strdup(rc.debug) : NULL; }
    if (v && *v) {
	if (!strcasecmp(v, "1") || !strcasecmp(v, "on") ||
	    !strcasecmp(v, "true") || !strcasecmp(v, "yes"))
	    cfg->debug = 1;
	else if (!strcasecmp(v, "0") || !strcasecmp(v, "off") ||
		 !strcasecmp(v, "false") || !strcasecmp(v, "no"))
	    cfg->debug = 0;
	else {
	    snprintf(cfg->err, sizeof(cfg->err),
		     "ash_debug expects on/off, got %s", v);
	    free(v);
	    return -1;
	}
    }
    free(v);

    /* Context compaction. Default on at a per-model byte threshold; both
     * values are bounded by ash_atoi_bounded, so a typo clamps and never
     * changes the wire shape or stops the loop. Env wins over rc. */
    v = ash_env("ASH_COMPACT_CHARS");
    if (!v || !*v) {
	free(v);
	v = rc.compact_chars[0] ? ash_strdup(rc.compact_chars) : NULL;
    }
    cfg->compact_chars = ash_atoi_bounded(v, ASH_COMPACT_MIN_CHARS,
					  ASH_COMPACT_MAX_CHARS,
					  ASH_COMPACT_DEFAULT_CHARS);
    /* An explicit 0 is the documented off switch; other bad values clamp. */
    if (v && !strcmp(v, "0"))
	cfg->compact_chars = 0;
    free(v);
    v = ash_env("ASH_COMPACT_KEEP_TURNS");
    if (!v || !*v) {
	free(v);
	v = rc.compact_keep_turns[0] ? ash_strdup(rc.compact_keep_turns) : NULL;
    }
    cfg->compact_keep_turns = ash_atoi_bounded(v, ASH_COMPACT_KEEP_MIN,
					       ASH_COMPACT_KEEP_MAX,
					       ASH_COMPACT_KEEP_DEFAULT);
    free(v);

    /* Explicit key: ASH_API_KEY / ASH_KEY env > ash_key line > api_key_env. */
    v = ash_env("ASH_API_KEY");
    if (!v || !*v) { free(v); v = ash_env("ASH_KEY"); }
    if (!v || !*v) { free(v); v = rc.key[0] ? ash_strdup(rc.key) : NULL; }
    if (v && *v) {
	if (resolve_explicit_key(v, cfg->api_key, sizeof(cfg->api_key),
				 cfg->err, sizeof(cfg->err)) != 0) {
	    free(v);
	    return -1;
	}
	free(v);
    } else {
	free(v);
	v = ash_env("ASH_API_KEY_ENV");
	if (!v || !*v) { free(v); v = rc.api_key_env[0] ? ash_strdup(rc.api_key_env) : NULL; }
	if (v && *v) {
	    char *k = ash_env(v);
	    if (k && *k)
		snprintf(cfg->api_key, sizeof(cfg->api_key), "%s", k);
	    free(k);
	}
	free(v);
    }
    return 0;
}
