/* router_parity.c - dev-only C probe. Reads one text per line from a file
 * (argv[1]) and prints "label<tab>confidence<tab>via" for each. Compiled by
 * tools/router_parity.py. Not part of the shipped runtime path. */
#include "ash_port.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int
main(int argc, char **argv)
{
    FILE *f;
    char line[8192];
    if (argc < 2)
	return 2;
    f = fopen(argv[1], "r");
    if (!f)
	return 2;
    while (fgets(line, sizeof(line), f)) {
	char label[32], via[64];
	double conf = 0;
	size_t k = strlen(line);
	while (k && (line[k - 1] == '\n' || line[k - 1] == '\r'))
	    line[--k] = '\0';
	if (!k)
	    continue;
	ash_router_parts(line, label, sizeof(label), &conf, via, sizeof(via));
	printf("%s\t%.3f\t%s\n", label, conf, via);
    }
    fclose(f);
    return 0;
}
