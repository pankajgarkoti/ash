/* ash_display.c - normal/debug result composition, byte-safe, no dashes.
 *
 * Normal mode: "> command" per executed command and one short final reply,
 * no exit codes, no output, no internal tags. Debug mode: full per-command
 * detail, exit codes, output, [ash done] and an audit summary.
 *
 * Bug-1 parity: a genuine heredoc is NOT shown as a giant block; it keeps a
 * bounded single-line summary. A batch of newline-separated commands in ONE
 * proposal is shown ONE PER "> " LINE, in order (Python converged parity).
 * The bounded summary is kept only for heredocs or very long single commands.
 * The executed command itself is never reformatted here.
 */
#include "ash_port.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SHOW_LINES 8
#define SHOW_COLS  120
#define MAX_BATCH_LINES 12

/* A heredoc has a << marker AND continuation lines. A here-string (<<<) is
 * not a heredoc. This only decides how a command is DISPLAYED; the executed
 * bytes are never touched. */
static int
has_heredoc(const char *cmd)
{
    const char *p = cmd ? cmd : "";
    if (!strchr(p, '\n'))
	return 0;
    while ((p = strstr(p, "<<")) != NULL) {
	p += 2;
	if (*p != '<')
	    return 1;          /* <<EOF, <<'EOF', <<-EOF */
    }
    return 0;
}

/* Count non-blank lines: a batched proposal has several. */
static int
nonblank_lines(const char *cmd)
{
    const char *p = cmd ? cmd : "";
    int n = 0;
    while (*p) {
	const char *e = strchr(p, '\n');
	size_t len = e ? (size_t) (e - p) : strlen(p);
	size_t i;
	int nonempty = 0;
	for (i = 0; i < len; i++)
	    if (p[i] != ' ' && p[i] != '\t' && p[i] != '\r') {
		nonempty = 1;
		break;
	    }
	if (nonempty)
	    n++;
	p = e ? e + 1 : p + len;
	if (!e)
	    break;
    }
    return n;
}

/* Append one display block for a command.
 *
 * Normal mode, batched proposal: several newline-separated commands with no
 * heredoc continuation are shown ONE PER LINE, each prefixed with "> ", in
 * order (the Python converged behaviour).
 *
 * Every command is shown as one single-line entry. For a heredoc or a very
 * long command only the first line is shown, with no continuation lines and
 * no "... (N more lines)" suffix. The executed bytes are never reformatted
 * here. */
static void
command_block(char **buf, size_t *len, size_t *cap, const char *command,
	      const char *prefix, int normal_mode)
{
    const char *p = command ? command : "";
    int total, heredoc, batch;

    total = nonblank_lines(p);
    if (total < 1)
	total = 1;
    heredoc = has_heredoc(p);
    batch = normal_mode && !heredoc && total > 1;

    if (!*p) {
	ash_buf_add(buf, len, cap, "%s\n", prefix);
	return;
    }
    if (batch) {
	int shown = 0;
	const char *q = p;
	while (*q) {
	    const char *e = strchr(q, '\n');
	    size_t n = e ? (size_t) (e - q) : strlen(q);
	    size_t a = 0, b = n, k;
	    char line[SHOW_COLS + 1];
	    while (a < b && (q[a] == ' ' || q[a] == '\t' || q[a] == '\r'))
		a++;
	    while (b > a && (q[b - 1] == ' ' || q[b - 1] == '\t' ||
			     q[b - 1] == '\r'))
		b--;
	    if (b > a) {
		for (k = 0; k < b - a && k < SHOW_COLS; k++)
		    line[k] = q[a + k];
		line[k] = '\0';
			if (shown < MAX_BATCH_LINES) {
		    ash_buf_add(buf, len, cap, "%s%s%s\n", prefix, line,
				(b - a) > SHOW_COLS ? " ..." : "");
		    shown++;
		} else {
		    break;
		}
	    }
	    q = e ? e + 1 : q + n;
	    if (!e)
		break;
	}
	return;
    }
    /* One entry per command: the first line only, no continuation and no
     * count suffix, in normal and debug modes alike. */
    {
	const char *e = strchr(p, '\n');
	size_t n = e ? (size_t) (e - p) : strlen(p);
	char line[SHOW_COLS + 1];
	size_t k;
	for (k = 0; k < n && k < SHOW_COLS; k++)
	    line[k] = p[k];
	line[k] = '\0';
	ash_buf_add(buf, len, cap, "%s%s%s\n", prefix, line,
		    n > SHOW_COLS ? " ..." : "");
    }
}

/* Strip [ash done] lines from a reply (normal mode hides the marker). */
static char *
strip_done(const char *s)
{
    char *out = (char *) malloc(strlen(s ? s : "") + 2);
    const char *p = s ? s : "";
    size_t k = 0;
    if (!out)
	return NULL;
    while (*p) {
	const char *e = strchr(p, '\n');
	size_t n = e ? (size_t) (e - p) : strlen(p);
	int is_done = (n >= 9 && strncmp(p, "[ash done]", 9) == 0);
	if (!is_done && n) {
	    memcpy(out + k, p, n);
	    k += n;
	    out[k++] = '\n';
	}
	p = e ? e + 1 : p + n;
	if (!e)
	    break;
    }
    if (k && out[k - 1] == '\n')
	k--;
    out[k] = '\0';
    return out;
}

/* Dedup set shared by the streaming writer and the composer. Takes ownership
 * of block: a new block is remembered and returns 1, a repeat is freed and
 * returns 0. This keeps one copy of each distinct display line. */
int
ash_display_seen_add(char ***seen, int *seen_n, int *seen_cap, char *block)
{
    int j;
    if (!block)
	return 0;
    for (j = 0; j < *seen_n; j++)
	if (!strcmp((*seen)[j], block)) {
	    free(block);
	    return 0;
	}
    if (*seen_n == *seen_cap) {
	*seen_cap = *seen_cap ? *seen_cap * 2 : 8;
	*seen = (char **) realloc(*seen, (size_t) *seen_cap * sizeof(char *));
    }
    (*seen)[(*seen_n)++] = ash_strdup(block);
    return 1;
}

void
ash_display_seen_free(char **seen, int n)
{
    int j;
    for (j = 0; j < n; j++)
	free(seen[j]);
    free(seen);
}

/* Append the first occurrence of a block to a composed buffer. */
static void
add_seen(char ***seen, int *seen_n, int *seen_cap, char **buf,
	 size_t *len, size_t *cap, char *block)
{
    if (ash_display_seen_add(seen, seen_n, seen_cap, block)) {
	ash_buf_add(buf, len, cap, "%s\n", block);
	free(block);
    }
}

/* Render one display event to the exact bytes compose would show for it.
 * The hygiene pass runs here so a streamed reply and a composed reply get
 * the same clean pane text. No trailing newline; caller adds it. */
char *
ash_display_event_block(const ash_disp_event_t *ev, int debug)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;

    if (!ev)
	return NULL;
    if (!strcmp(ev->kind, "exec")) {
	if (!debug) {
	    command_block(&buf, &len, &cap, ev->command, "> ", 1);
	} else {
	    command_block(&buf, &len, &cap, ev->command, "ash: executed ", 0);
	    ash_buf_add(&buf, &len, &cap, "exit: %d\n", ev->exit_code);
	    if (ev->output[0]) {
		const char *p = ev->output;
		while (*p) {
		    const char *e = strchr(p, '\n');
		    size_t m = e ? (size_t) (e - p) : strlen(p);
		    ash_buf_add(&buf, &len, &cap, "%.*s\n", (int) m, p);
		    p = e ? e + 1 : p + m;
		    if (!e)
			break;
		}
	    }
	}
    } else if (!strcmp(ev->kind, "deny")) {
	buf = (char *) malloc(strlen(ev->reason) + 32);
	if (buf)
	    snprintf(buf, strlen(ev->reason) + 32, "ash: denied: %s",
		     ev->reason);
    } else if (!strcmp(ev->kind, "reply")) {
	char *plain = ash_plain_text(ev->reply);
	char *clean = ash_clean_display_reply(plain ? plain : "");
	char *shown = debug ? clean : strip_done(clean ? clean : "");
	if (shown) {
	    size_t k = strlen(shown);
	    while (k && (shown[k - 1] == '\n' || shown[k - 1] == ' '))
		shown[--k] = '\0';
	    if (*shown)
		ash_buf_add(&buf, &len, &cap, "%s", shown);
	    if (shown != clean)
		free(shown);
	}
	free(clean);
	free(plain);
    }
    if (len && buf && buf[len - 1] == '\n')
	buf[--len] = '\0';
    if (!buf) {
	buf = (char *) malloc(1);
	if (buf)
	    buf[0] = '\0';
    }
    return buf;
}

/* Debug audit lines, emitted last in both paths. */
char *
ash_display_footer(int debug, int turns, const char *reason, int max_turns,
		   int proposals, int executed, int denied, int duplicates)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;

    if (!debug)
	return NULL;
    if (reason && *reason) {
	if (max_turns > 0)
	    ash_buf_add(&buf, &len, &cap,
			"[ash done] turns=%d/%d reason=%s\n",
			turns, max_turns, reason);
	else
	    ash_buf_add(&buf, &len, &cap,
			"[ash done] turns=%d reason=%s\n", turns, reason);
    }
    ash_buf_add(&buf, &len, &cap,
		"[ash debug] turns=%d reason=%s proposals=%d executed=%d "
		"denied=%d duplicates=%d\n",
		turns, reason ? reason : "", proposals, executed, denied,
		duplicates);
    if (len && buf[len - 1] == '\n')
	buf[--len] = '\0';
    if (!buf) {
	buf = (char *) malloc(1);
	if (buf)
	    buf[0] = '\0';
    }
    return buf;
}

char *
ash_display_compose(ash_disp_event_t *events, int n, int debug,
		    int turns, const char *reason, int max_turns,
		    int proposals, int executed, int denied, int duplicates)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    char **seen = NULL;
    int seen_n = 0, seen_cap = 0;
    int i;

    for (i = 0; i < n; i++) {
	char *b = ash_display_event_block(&events[i], debug);
	add_seen(&seen, &seen_n, &seen_cap, &buf, &len, &cap, b);
    }
    {
	char *footer = ash_display_footer(debug, turns, reason, max_turns,
					  proposals, executed, denied,
					  duplicates);
	if (footer && *footer)
	    ash_buf_add(&buf, &len, &cap, "%s\n", footer);
	free(footer);
    }

    ash_display_seen_free(seen, seen_n);
    if (len && buf[len - 1] == '\n')
	buf[--len] = '\0';
    if (!buf) {
	buf = (char *) malloc(1);
	if (buf)
	    buf[0] = '\0';
    }
    return buf;
}
