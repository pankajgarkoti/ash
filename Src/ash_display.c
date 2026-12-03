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
 * The bounded single-line summary (first line + "... (N more lines)") is
 * kept ONLY for genuine heredocs, a very long single command, or debug
 * detail. The executed command bytes are never reformatted here. */
static void
command_block(char **buf, size_t *len, size_t *cap, const char *command,
	      const char *prefix, const char *cont_prefix, int max_lines,
	      int normal_mode)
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
		    ash_buf_add(buf, len, cap,
				"%s... (%d more commands)\n", cont_prefix,
				total - MAX_BATCH_LINES);
		    break;
		}
	    }
	    q = e ? e + 1 : q + n;
	    if (!e)
		break;
	}
	return;
    }
    /* Bounded single-line summary: heredoc, very long single command, or
     * debug detail. */
    {
	int line_no = 0, shown = 0;
	while (*p) {
	    const char *e = strchr(p, '\n');
	    size_t n = e ? (size_t) (e - p) : strlen(p);
	    char line[SHOW_COLS + 1];
	    size_t k;
	    for (k = 0; k < n && k < SHOW_COLS; k++)
		line[k] = p[k];
	    line[k] = '\0';
	    if (shown < max_lines) {
		ash_buf_add(buf, len, cap, "%s%s%s\n",
			    line_no == 0 ? prefix : cont_prefix, line,
			    n > SHOW_COLS ? " ..." : "");
		shown++;
	    } else {
		break;
	    }
	    line_no++;
	    p = e ? e + 1 : p + n;
	    if (!e)
		break;
	}
	if (total > max_lines)
	    ash_buf_add(buf, len, cap, "%s... (%d more lines)\n", cont_prefix,
			total - max_lines);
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

/* Dedupe whole blocks; append the first occurrence of each. */
static void
add_seen(char ***seen, int *seen_n, int *seen_cap, char **buf,
	 size_t *len, size_t *cap, char *block)
{
    int j;
    if (!block)
	return;
    for (j = 0; j < *seen_n; j++)
	if (!strcmp((*seen)[j], block)) {
	    free(block);
	    return;
	}
    if (*seen_n == *seen_cap) {
	*seen_cap = *seen_cap ? *seen_cap * 2 : 8;
	*seen = (char **) realloc(*seen, (size_t) *seen_cap * sizeof(char *));
    }
    (*seen)[(*seen_n)++] = ash_strdup(block);
    ash_buf_add(buf, len, cap, "%s\n", block);
    free(block);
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
    int i, j;

    for (i = 0; i < n; i++) {
	ash_disp_event_t *ev = &events[i];
	if (!strcmp(ev->kind, "exec")) {
	    char *b = NULL;
	    size_t bl = 0, bc = 0;
	    if (!debug) {
		command_block(&b, &bl, &bc, ev->command, "> ", "  ", 1, 1);
	    } else {
		command_block(&b, &bl, &bc, ev->command, "ash: executed ", "  ",
			      SHOW_LINES, 0);
		ash_buf_add(&b, &bl, &bc, "exit: %d\n", ev->exit_code);
		if (ev->output[0]) {
		    const char *p = ev->output;
		    while (*p) {
			const char *e = strchr(p, '\n');
			size_t m = e ? (size_t) (e - p) : strlen(p);
			ash_buf_add(&b, &bl, &bc, "%.*s\n", (int) m, p);
			p = e ? e + 1 : p + m;
			if (!e)
			    break;
		    }
		}
	    }
	    if (bl && b[bl - 1] == '\n')
		b[--bl] = '\0';
	    add_seen(&seen, &seen_n, &seen_cap, &buf, &len, &cap, b);
	} else if (!strcmp(ev->kind, "deny")) {
	    char *b = (char *) malloc(strlen(ev->reason) + 32);
	    if (b) {
		snprintf(b, strlen(ev->reason) + 32, "ash: denied: %s",
			 ev->reason);
		add_seen(&seen, &seen_n, &seen_cap, &buf, &len, &cap, b);
	    }
	} else if (!strcmp(ev->kind, "bg")) {
	    /* Background start and completion notices are user-visible in
	     * normal mode, without becoming the final model reply. */
	    if (ev->reply[0])
		add_seen(&seen, &seen_n, &seen_cap, &buf, &len, &cap,
			 ash_strdup(ev->reply));
	} else if (!strcmp(ev->kind, "reply")) {
	    /* Show each reply where it was produced, between the commands
	     * that follow in later turns. add_seen keeps one copy per
	     * distinct text and drops a repeat. */
	    char *plain = ash_plain_text(ev->reply);
	    char *clean = debug ? ash_strdup(plain) : strip_done(plain);
	    if (clean) {
		size_t k = strlen(clean);
		while (k && (clean[k - 1] == '\n' || clean[k - 1] == ' '))
		    clean[--k] = '\0';
		if (*clean)
		    add_seen(&seen, &seen_n, &seen_cap, &buf, &len, &cap,
			     ash_strdup(clean));
		free(clean);
	    }
	    free(plain);
	}
    }

    if (debug) {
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
    }

    for (j = 0; j < seen_n; j++)
	free(seen[j]);
    free(seen);
    if (len && buf[len - 1] == '\n')
	buf[--len] = '\0';
    if (!buf) {
	buf = (char *) malloc(1);
	if (buf)
	    buf[0] = '\0';
    }
    return buf;
}
