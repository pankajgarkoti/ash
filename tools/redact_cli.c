/* redact_cli.c - byte-exact test harness for Src/ash_redact.c.
 *
 * Reads one line (or all of stdin) as raw bytes, runs ash_clean_and_redact()
 * and writes the result verbatim. Used by tests/test_redact.py so the C port,
 * not only the Python source of truth, is covered by exact-byte assertions.
 * No network, no credentials, no zsh headers.
 */
#include "ash_port.h"

#include <stdio.h>
#include <stdlib.h>

char *ash_clean_and_redact(const char *text);

int
main(void)
{
    size_t cap = 4096, len = 0;
    char *in = (char *) malloc(cap);
    int c;
    char *out;

    if (!in)
	return 2;
    while ((c = getchar()) != EOF) {
	if (len + 2 > cap) {
	    char *n;
	    cap *= 2;
	    n = (char *) realloc(in, cap);
	    if (!n) {
		free(in);
		return 2;
	    }
	    in = n;
	}
	in[len++] = (char) c;
    }
    in[len] = '\0';
    out = ash_clean_and_redact(in);
    if (!out) {
	free(in);
	return 2;
    }
    fputs(out, stdout);
    free(out);
    free(in);
    return 0;
}
