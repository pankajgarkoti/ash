/* ash_display.c - normal/debug result composition, byte-safe, no dashes.
 *
 * Normal mode: "> command" per executed command and one short final reply,
 * no exit codes, no output, no internal tags. Debug mode: full per-command
 * detail, exit codes, output, [ash done] and an audit summary.
 *
 * Bug-1 parity: a multi-line proposed command (a heredoc) is NOT shown as a
 * giant block. Its first line is displayed normally and continuation lines
 * are shown indented and bounded, so indentation stays visible but the pane
 * stays readable. The executed command itself is never reformatted here.
 */
#include "ash_port.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SHOW_LINES 8
#define SHOW_COLS  120

/* Append one display block for a command. Normal mode shows only the first
 * line and a "... (N more lines)" marker; debug mode shows up to SHOW_LINES
 * lines, indented. Either way a heredoc is never shown as a giant block. */
static void
command_block(char **buf, size_t *len, size_t *cap, const char *command,
	      const char *prefix, const char *cont_prefix, int max_lines)
{
    const char *p = command ? command : "";
    int line_no = 0, shown = 0, total = 0;
    const char *q;

    for (q = p; *q; q++)
	if (*q == '\n')
	    total++;
    if (*p)
	total++;
    if (total < 1)
	total = 1;
    if (!*p) {
	ash_buf_add(buf, len, cap, "%s\n", prefix);
	return;
    }
    while (*p) {
	const char *e = strchr(p, '\n');
	size_t n = e ? (size_t) (e - p) : strlen(p);
	char line[SHOW_COLS + 1];
	size_t k;
	for (k = 0; k < n && k < SHOW_COLS; k++)
	    line[k] = p[k];
	line[k] = '\0';
	if (shown < max_lines) {
	    ash_buf_add(buf, len, cap, "%s%s\n",
			line_no == 0 ? prefix : cont_prefix, line);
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
    char *final_reply = NULL;
    int i, j;

    for (i = 0; i < n; i++) {
	ash_disp_event_t *ev = &events[i];
	if (!strcmp(ev->kind, "exec")) {
	    char *b = NULL;
	    size_t bl = 0, bc = 0;
	    if (!debug) {
		command_block(&b, &bl, &bc, ev->command, "> ", "  ", 1);
	    } else {
		command_block(&b, &bl, &bc, ev->command, "ash: executed ", "  ",
			      SHOW_LINES);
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
	} else if (!strcmp(ev->kind, "reply")) {
	    free(final_reply);
	    final_reply = ash_strdup(ev->reply);
	}
    }

    if (final_reply && *final_reply) {
	char *plain = ash_plain_text(final_reply);
	char *clean = debug ? ash_strdup(plain) : strip_done(plain);
	if (clean) {
	    size_t k = strlen(clean);
	    while (k && (clean[k - 1] == '\n' || clean[k - 1] == ' '))
		clean[--k] = '\0';
	    if (*clean)
		ash_buf_add(&buf, &len, &cap, "%s\n", clean);
	    free(clean);
	}
	free(plain);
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
    free(final_reply);
    if (len && buf[len - 1] == '\n')
	buf[--len] = '\0';
    if (!buf) {
	buf = (char *) malloc(1);
	if (buf)
	    buf[0] = '\0';
    }
    return buf;
}
