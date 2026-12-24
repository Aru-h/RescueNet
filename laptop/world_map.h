#ifndef WORLD_MAP_H
#define WORLD_MAP_H

/* Reading a real place's sector from a map file (--map=FILE), in place of the generated city. The file is made by
 * data/real_cities/import_antakya.py; the format is described at the top of world_map.c. Laptop only.
 * Returns 0 and puts the map in use for every world generated from then on, or -1 with the reason on stderr. */
int world_map_load(const char *path);

#endif
