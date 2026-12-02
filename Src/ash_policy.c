/* ash_policy.c - pure policy gate, a port of src/ash_policy.py.
 *
 * No subprocess, no file writes, no state mutation, no execution. decide()
 * returns allow/confirm/deny; the agent decides what an admitted decision
 * means for execution. Risk is classified over shell chains and subshells so
 * "ls && rm -rf ./build" is destructive, not read-only.
 */
#include "ash_port.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#define MAX_ATTEMPTS 2

const char *
ash_risk_name(int risk)
{
    switch (risk) {
    case ASH_RISK_DESTRUCTIVE: return "destructive";
    case ASH_RISK_OUTWARD:    return "outward";
    case ASH_RISK_STATE:      return "state-changing";
    default:                  return "read-only";
    }
}

const char *
ash_decision_name(int decision)
{
    switch (decision) {
    case ASH_DEC_ALLOW:   return "allow";
    case ASH_DEC_CONFIRM: return "confirm";
    default:              return "deny";
    }
}

/* ---- tokenizer (shlex-like, quote aware, whitespace delimited) ---- */
static int
tok_split(const char *s, char ***out)
{
    const char *p = s ? s : "";
    char **arr = NULL;
    int n = 0, cap = 0;
    char tok[ASH_MAX_TEXT];
    int k;

    while (*p) {
	while (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r')
	    p++;
	if (!*p)
	    break;
	k = 0;
	while (*p && *p != ' ' && *p != '\t' && *p != '\n' && *p != '\r') {
	    if ((*p == '\'' || *p == '"') && k == 0) {
		char quote = *p++;
		while (*p && *p != quote) {
		    if (k < (int) sizeof(tok) - 1)
			tok[k++] = *p;
		    p++;
		}
		if (*p == quote)
		    p++;
		continue;
	    }
	    if (*p == '\\' && p[1] && k < (int) sizeof(tok) - 1) {
		p++;
		tok[k++] = *p++;
		continue;
	    }
	    if (k < (int) sizeof(tok) - 1)
		tok[k++] = *p;
	    p++;
	}
	tok[k] = '\0';
	if (n == cap) {
	    cap = cap ? cap * 2 : 8;
	    arr = (char **) realloc(arr, (size_t) cap * sizeof(char *));
	    if (!arr) {
		*out = NULL;
		return 0;
	    }
	}
	arr[n++] = ash_strdup(tok);
    }
    *out = arr;
    return n;
}

static void
tok_free(char **toks, int n)
{
    int i;
    for (i = 0; i < n; i++)
	free(toks[i]);
    free(toks);
}

static int
tok_has(char **toks, int n, const char *word)
{
    int i;
    for (i = 0; i < n; i++)
	if (toks[i] && !strcmp(toks[i], word))
	    return 1;
    return 0;
}

/* Python's args = toks[1:]; these check the first / second argument. */
static int
arg1_is(char **toks, int n, const char *word)
{
    return n > 1 && toks[1] && !strcasecmp(toks[1], word);
}

static int
arg2_is(char **toks, int n, const char *word)
{
    return n > 2 && toks[2] && !strcasecmp(toks[2], word);
}

static int
tok_flag(char **toks, int n, const char *flag)
{
    int i;
    for (i = 1; i < n; i++)
	if (toks[i] && !strcmp(toks[i], flag))
	    return 1;
    return 0;
}

/* Does args[1..] start with the given words? */
static int
tok_args_start(char **toks, int n, const char *a, const char *b)
{
    if (!arg1_is(toks, n, a))
	return 0;
    if (!b)
	return 1;
    return arg2_is(toks, n, b);
}

/* Join args[1..] lowercased into a buffer for substring checks. */
static void
args_join(char **toks, int n, char *out, size_t cap)
{
    int i;
    size_t len = 0;
    out[0] = '\0';
    for (i = 1; i < n; i++) {
	size_t l;
	if (!toks[i])
	    continue;
	if (len)
	    len += (size_t) snprintf(out + len, cap - len, " ");
	for (l = 0; toks[i][l] && len + 1 < cap; l++)
	    out[len++] = (char) tolower((unsigned char) toks[i][l]);
	out[len] = '\0';
    }
}

static int
in_set(const char *needle, const char *const *set)
{
    int i;
    for (i = 0; set[i]; i++)
	if (!strcasecmp(needle, set[i]))
	    return 1;
    return 0;
}

static int
contains_word(const char *joined, const char *word)
{
    /* word appears as a whitespace-delimited token in joined */
    size_t wl = strlen(word);
    const char *p = joined;
    while ((p = strstr(p, word)) != NULL) {
	int before = (p == joined) || p[-1] == ' ';
	int after = p[wl] == '\0' || p[wl] == ' ';
	if (before && after)
	    return 1;
	p += wl;
    }
    return 0;
}

static int
redirected(const char *segment)
{
    const char *p = segment;
    while (*p) {
	if (*p == '>') {
	    const char prev = (p == segment) ? 0 : p[-1];
	    if (prev != '<' && prev != '&' && prev != '|' &&
		!(prev >= '0' && prev <= '9') && p[1] != '&')
		return 1;
	}
	p++;
    }
    return 0;
}

static int
base_risk(char **toks, int n, const char *segment)
{
    static const char *const destructive[] = {
	"rm", "unlink", "shred", "wipe", "srm", "mkfs", "truncate",
	"dd", "rmdir", NULL };
    static const char *const state_cmds[] = {
	"mkdir", "touch", "mv", "cp", "ln", "chmod", "chown", "chgrp",
	"tee", "patch", "install", "export", "unset", "set", "source",
	"alias", "unalias", "crontab", NULL };
    static const char *const pkg[] = {
	"pip", "pip3", "npm", "yarn", "dnf", "yum", "apt", "apt-get",
	"brew", "cargo", "gem", NULL };
    static const char *const git_state[] = {
	"add", "commit", "tag", "stash", "branch", "switch", "checkout",
	"merge", "rebase", "pull", "fetch", "config", "remote", "apply",
	"am", "revert", "cherry-pick", "reset", "submodule", "worktree",
	NULL };
    static const char *const cloud[] = {
	"aws", "gcloud", "az", "kubectl", "helm", "terraform", NULL };
    char joined[ASH_MAX_TEXT];
    char cmd[256];
    int i;

    if (n <= 0 || !toks[0])
	return ASH_RISK_RO;
    snprintf(cmd, sizeof(cmd), "%s", toks[0]);
    {
	char *slash = strrchr(cmd, '/');
	if (slash)
	    memmove(cmd, slash + 1, strlen(slash));
	for (i = 0; cmd[i]; i++)
	    cmd[i] = (char) tolower((unsigned char) cmd[i]);
    }
    args_join(toks, n, joined, sizeof(joined));

    /* Destructive signatures. */
    if (in_set(cmd, destructive))
	return ASH_RISK_DESTRUCTIVE;
    if (!strcmp(cmd, "find") && (tok_has(toks, n, "-delete") ||
				 strstr(joined, "-exec rm") != NULL))
	return ASH_RISK_DESTRUCTIVE;
    if (!strcmp(cmd, "git")) {
	int force = tok_flag(toks, n, "--force") || tok_flag(toks, n, "-f") ||
		    tok_flag(toks, n, "--force-with-lease");
	if (arg1_is(toks, n, "push") && force)
	    return ASH_RISK_DESTRUCTIVE;
	if (arg1_is(toks, n, "reset") && tok_has(toks, n, "--hard"))
	    return ASH_RISK_DESTRUCTIVE;
	if (arg1_is(toks, n, "clean") &&
	    (force || tok_flag(toks, n, "-d") || tok_flag(toks, n, "-x")))
	    return ASH_RISK_DESTRUCTIVE;
	if ((arg1_is(toks, n, "checkout") || arg1_is(toks, n, "restore")) &&
	    tok_has(toks, n, "--"))
	    return ASH_RISK_DESTRUCTIVE;
    }
    if (in_set(cmd, (const char *const[]){ "kill", "pkill", "killall", NULL }) &&
	(tok_flag(toks, n, "-9") || tok_flag(toks, n, "-KILL") ||
	 tok_flag(toks, n, "--kill")))
	return ASH_RISK_DESTRUCTIVE;
    if ((!strcmp(cmd, "systemctl") || !strcmp(cmd, "service")) &&
	(arg1_is(toks, n, "stop") || arg1_is(toks, n, "disable") ||
	 arg1_is(toks, n, "mask")))
	return ASH_RISK_DESTRUCTIVE;
    if (in_set(cmd, cloud) &&
	(contains_word(joined, "delete") || contains_word(joined, "terminate") ||
	 contains_word(joined, "destroy") || contains_word(joined, "prune") ||
	 contains_word(joined, "purge") || contains_word(joined, "remove")))
	return ASH_RISK_DESTRUCTIVE;
    if (!strcmp(cmd, "docker") &&
	(strstr(joined, "rm -f") || strstr(joined, "system prune") ||
	 strstr(joined, "image rm") || strstr(joined, "container rm") ||
	 contains_word(joined, "prune")))
	return ASH_RISK_DESTRUCTIVE;
    if (strstr(joined, "drop table") || strstr(joined, "truncate table") ||
	strstr(joined, "delete from"))
	return ASH_RISK_DESTRUCTIVE;

    /* Outward signatures. */
    if (!strcmp(cmd, "git") && arg1_is(toks, n, "push"))
	return ASH_RISK_OUTWARD;
    if (!strcmp(cmd, "git") && tok_args_start(toks, n, "send", "email"))
	return ASH_RISK_OUTWARD;
    if (!strcmp(cmd, "gh") && n > 1 &&
	in_set(toks[1], (const char *const[]){ "pr", "issue", "release",
					       "gist", "api", NULL }) &&
	(contains_word(joined, "create") || contains_word(joined, "comment") ||
	 contains_word(joined, "merge") || contains_word(joined, "close") ||
	 contains_word(joined, "approve") || contains_word(joined, "edit") ||
	 contains_word(joined, "upload")))
	return ASH_RISK_OUTWARD;
    if (!strcmp(cmd, "curl") &&
	(strstr(joined, "-x post") || strstr(joined, "--request post") ||
	 tok_flag(toks, n, "-d") || tok_flag(toks, n, "-F") ||
	 tok_flag(toks, n, "-T") || strstr(joined, "--data") ||
	 strstr(joined, "--form") || strstr(joined, "--upload-file")))
	return ASH_RISK_OUTWARD;
    if (!strcmp(cmd, "wget") &&
	(strstr(joined, "--post-data") || strstr(joined, "--post-file") ||
	 strstr(joined, "--method=post") || strstr(joined, "--method=put")))
	return ASH_RISK_OUTWARD;
    if (in_set(cmd, (const char *const[]){ "scp", "sftp", "ssh", "mail",
					   "sendmail", NULL }))
	return ASH_RISK_OUTWARD;
    if (!strcmp(cmd, "rsync") && (strchr(joined, '@') || strstr(joined, "://")))
	return ASH_RISK_OUTWARD;
    if ((!strcmp(cmd, "docker") || !strcmp(cmd, "npm") ||
	 !strcmp(cmd, "yarn") || !strcmp(cmd, "twine")) &&
	(arg1_is(toks, n, "push") || arg1_is(toks, n, "publish") ||
	 arg1_is(toks, n, "upload")))
	return ASH_RISK_OUTWARD;
    if (in_set(cmd, cloud) &&
	(contains_word(joined, "create") || contains_word(joined, "start") ||
	 contains_word(joined, "run-instances") ||
	 contains_word(joined, "publish") || contains_word(joined, "upload")))
	return ASH_RISK_OUTWARD;

    /* State-changing signatures. */
    if (in_set(cmd, state_cmds))
	return ASH_RISK_STATE;
    if (!strcmp(cmd, "sed") &&
	(tok_flag(toks, n, "-i") || tok_flag(toks, n, "--in-place") ||
	 strstr(joined, "--in-place")))
	return ASH_RISK_STATE;
    if (in_set(cmd, pkg) &&
	(arg1_is(toks, n, "install") || arg1_is(toks, n, "uninstall") ||
	 arg1_is(toks, n, "remove") || arg1_is(toks, n, "update") ||
	 arg1_is(toks, n, "upgrade") || arg1_is(toks, n, "add")))
	return ASH_RISK_STATE;
    if ((!strcmp(cmd, "systemctl") || !strcmp(cmd, "service")) &&
	(arg1_is(toks, n, "start") || arg1_is(toks, n, "restart") ||
	 arg1_is(toks, n, "enable") || arg1_is(toks, n, "reload")))
	return ASH_RISK_STATE;
    if (in_set(cmd, cloud))
	return ASH_RISK_STATE;
    if (!strcmp(cmd, "docker") &&
	(arg1_is(toks, n, "run") || arg1_is(toks, n, "start") ||
	 arg1_is(toks, n, "stop") || arg1_is(toks, n, "exec")))
	return ASH_RISK_STATE;
    if (!strcmp(cmd, "git") && n > 1 && in_set(toks[1], git_state))
	return ASH_RISK_STATE;
    if (redirected(segment))
	return ASH_RISK_STATE;
    return ASH_RISK_RO;
}

/* Peel sudo/env/wrappers; return inner command for sh -c / xargs. */
static void
unwrap(char **toks, int n, int *start, int *mode, char **sub)
{
    static const char *const shells[] = { "sh", "bash", "zsh", "dash", "ksh", NULL };
    static const char *const wrappers[] = { "command", "builtin", "nice",
					    "time", NULL };
    int i = 0;
    *sub = NULL;
    *mode = 0;
    while (i < n) {
	char *t = toks[i];
	int low_shell = in_set(t, shells);
	if (isalpha((unsigned char) t[0]) && strchr(t, '=') && t[0] != '-') {
	    char *eq = strchr(t, '=');
	    int allvar = 1, j;
	    for (j = 0; j < (int) (eq - t); j++)
		if (!isalnum((unsigned char) t[j]) && t[j] != '_')
		    allvar = 0;
	    if (allvar) { i++; continue; }
	}
	if (!strcasecmp(t, "sudo")) {
	    i++;
	    if (i < n && toks[i][0] == '-') {
		i++;
		if (i < n && toks[i][0] != '-')
		    i++;
	    }
	    continue;
	}
	if (!strcasecmp(t, "env")) {
	    i++;
	    while (i < n && toks[i][0] == '-')
		i++;
	    continue;
	}
	if (in_set(t, wrappers)) {
	    i++;
	    if (i < n && toks[i][0] == '-') {
		i++;
		if (i < n && toks[i][0] != '-')
		    i++;
	    }
	    continue;
	}
	if (low_shell && i + 1 < n &&
	    (!strcmp(toks[i + 1], "-c") || !strcmp(toks[i + 1], "-lc"))) {
	    int j;
	    char *buf = (char *) malloc(ASH_MAX_TEXT);
	    size_t len = 0;
	    if (!buf)
		break;
	    buf[0] = '\0';
	    for (j = i + 2; j < n; j++) {
		size_t l = strlen(toks[j]);
		if (len + l + 2 >= ASH_MAX_TEXT)
		    break;
		if (len)
		    buf[len++] = ' ';
		memcpy(buf + len, toks[j], l);
		len += l;
		buf[len] = '\0';
	    }
	    *sub = buf;
	    *mode = 1;
	    return;
	}
	if (!strcasecmp(t, "xargs") && i + 1 < n) {
	    int j;
	    char *buf = (char *) malloc(ASH_MAX_TEXT);
	    size_t len = 0;
	    if (!buf)
		break;
	    buf[0] = '\0';
	    for (j = i + 1; j < n; j++) {
		size_t l = strlen(toks[j]);
		if (len + l + 2 >= ASH_MAX_TEXT)
		    break;
		if (len)
		    buf[len++] = ' ';
		memcpy(buf + len, toks[j], l);
		len += l;
		buf[len] = '\0';
	    }
	    *sub = buf;
	    *mode = 1;
	    return;
	}
	break;
    }
    *start = i;
}

static int
segment_risk(const char *segment, int depth)
{
    char **toks = NULL;
    int n, start, mode;
    char *sub = NULL;
    int risk;
    char trimmed[ASH_MAX_TEXT];

    if (depth > 3)
	return ASH_RISK_RO;
    snprintf(trimmed, sizeof(trimmed), "%s", segment ? segment : "");
    {
	size_t k = strlen(trimmed);
	while (k && isspace((unsigned char) trimmed[k - 1]))
	    trimmed[--k] = '\0';
    }
    if (!trimmed[0])
	return ASH_RISK_RO;
    n = tok_split(trimmed, &toks);
    unwrap(toks, n, &start, &mode, &sub);
    if (mode == 1 && sub) {
	risk = segment_risk(sub, depth + 1);
	free(sub);
    } else {
	risk = base_risk(toks + start, n - start, trimmed);
    }
    tok_free(toks, n);
    return risk;
}

int
ash_classify_risk(const char *command)
{
    char text[ASH_MAX_TEXT];
    int maxrisk = ASH_RISK_RO, r;
    const char *p;

    if (!command || !*command)
	return ASH_RISK_RO;
    snprintf(text, sizeof(text), "%s", command);
    /* Split on && || ; | \n and score each segment. */
    {
	char seg[ASH_MAX_TEXT];
	size_t k = 0;
	for (p = text; ; p++) {
	    if (*p == '\0' || *p == '\n' || *p == ';' || *p == '|' ||
		(*p == '&' && p[1] == '&')) {
		seg[k] = '\0';
		if (k) {
		    r = segment_risk(seg, 0);
		    if (r > maxrisk)
			maxrisk = r;
		}
		k = 0;
		if (*p == '\0')
		    break;
		if ((*p == '&' && p[1] == '&') || (*p == '|' && p[1] == '|'))
		    p++;
		continue;
	    }
	    if (k < sizeof(seg) - 1)
		seg[k++] = *p;
	}
    }
    /* Command substitutions: $(...) and backticks. */
    for (p = text; *p; p++) {
	const char *inner = NULL;
	size_t il = 0;
	if (*p == '$' && p[1] == '(') {
	    inner = p + 2;
	    const char *e = strchr(inner, ')');
	    if (e) il = (size_t) (e - inner);
	    p = e ? e : p;
	} else if (*p == '`') {
	    inner = p + 1;
	    const char *e = strchr(inner, '`');
	    if (e) il = (size_t) (e - inner);
	    p = e ? e : p;
	}
	if (inner && il) {
	    char sub[ASH_MAX_TEXT];
	    snprintf(sub, sizeof(sub), "%.*s", (int) il, inner);
	    r = segment_risk(sub, 0);
	    if (r > maxrisk)
		maxrisk = r;
	}
    }
    return maxrisk;
}

int
ash_policy_decide(const char *command, int level, int trigger,
		  int attempt, ash_decision_t *out)
{
    int risk, admitted;
    const char *tname;

    memset(out, 0, sizeof(*out));
    out->level = level;
    out->trigger = trigger;
    out->attempt = attempt;
    snprintf(out->command, sizeof(out->command), "%s", command ? command : "");
    /* No trimming: the command is byte-exact, including a heredoc's
     * trailing newline and indentation. Execution uses the agent's own
     * byte-exact action text, never this display copy. */
    risk = ash_classify_risk(out->command);
    out->risk = risk;

    if (level == 0) {
	out->decision = ASH_DEC_DENY;
	snprintf(out->reason, sizeof(out->reason),
		 "L0 is shell-only; propose is not admitted");
	return 0;
    }
    if (attempt > MAX_ATTEMPTS) {
	out->decision = ASH_DEC_DENY;
	snprintf(out->reason, sizeof(out->reason),
		 "attempt cap of %d reached; no further agent attempts",
		 MAX_ATTEMPTS);
	return 0;
    }
    admitted = (trigger == ASH_TRG_SIGIL || trigger == ASH_TRG_NL ||
		(level == 2 && trigger == ASH_TRG_FALLBACK) ||
		(level == 3 && (trigger == ASH_TRG_FALLBACK ||
				trigger == ASH_TRG_REPAIR)));
    tname = (trigger == ASH_TRG_SIGIL ? "sigil" :
	     trigger == ASH_TRG_NL ? "nl" :
	     trigger == ASH_TRG_FALLBACK ? "fallback" :
	     trigger == ASH_TRG_REPAIR ? "repair" : "auto");
    if (!admitted) {
	out->decision = ASH_DEC_DENY;
	snprintf(out->reason, sizeof(out->reason),
		 "L%d does not admit a %s proposal", level, tname);
	return 0;
    }
    if (risk == ASH_RISK_DESTRUCTIVE || risk == ASH_RISK_OUTWARD) {
	out->decision = ASH_DEC_CONFIRM;
	snprintf(out->reason, sizeof(out->reason),
		 "%s action always requires explicit confirm, even under '?'",
		 ash_risk_name(risk));
	return 0;
    }
    if (risk == ASH_RISK_STATE && level == 1) {
	out->decision = ASH_DEC_CONFIRM;
	snprintf(out->reason, sizeof(out->reason),
		 "L1 conservative default: state-changing action requires confirm");
	return 0;
    }
    out->decision = ASH_DEC_ALLOW;
    snprintf(out->reason, sizeof(out->reason),
	     "%s action admitted at L%d via %s", ash_risk_name(risk), level,
	     tname);
    return 0;
}

int
ash_should_execute(int level, int decision)
{
    return level != 0 && (decision == ASH_DEC_ALLOW || decision == ASH_DEC_CONFIRM);
}
