/*
 * The map file of one real sector. Plain text, so that a map can be read and compared in a pull request:
 *
 *   RESCUENET-MAP 1
 *   name antakya_c8_r10
 *   grid 36 36
 *   quake X Y MAGNITUDE_X10       the epicentre in this sector's cells (far outside it), e.g. 7821 -11410 78
 *   ground                        36 rows, north first, one character a cell: '.' land, ':' land that cannot be reached
 *                                 in this sector (across a river), '~' water, '1'-'4' road by class
 *   ...                           (service, local, collector, arterial), 'a'-'d' the same as a bridge over water
 *   blocked                       36 rows: '#' a road cell blocked by debris, '.' not
 *   assembly                      36 rows: '+' open ground that can be an assembly point, '.' not
 *   zones                         36 rows: the search zone '0'-'9' of each cell
 *   centres X Y ...               ten pairs: each search zone's centre cell
 *   buildings N                   N lines: X Y W H FLOORS DAMAGE COUNT (top-left cell; damage 0-100; real buildings in it)
 *   end
 *
 * Everything is checked: a map that does not fit the simulator is refused, never repaired silently.
 */
#include <stdio.h>
#include <string.h>

#include "environment.h"
#include "world_map.h"

static EnvironmentMap_t s_map;

static int bad(FILE *f, const char *path, const char *what)
{
    fprintf(stderr, "map %s: %s\n", path, what);
    if(f)
        fclose(f);
    return -1;
}

/* one 36-row block under its keyword; every character must be in allowed */
static int read_rows(FILE *f, const char *keyword, const char *allowed, char rows[GRID_HEIGHT][GRID_WIDTH + 1])
{
    char word[32];
    if(fscanf(f, "%31s", word) != 1 || strcmp(word, keyword) != 0)
        return -1;
    for(int y = 0; y < GRID_HEIGHT; y++)
    {
        char line[128];
        if(fscanf(f, "%127s", line) != 1 || strlen(line) != GRID_WIDTH || strspn(line, allowed) != GRID_WIDTH)
            return -1;
        memcpy(rows[y], line, GRID_WIDTH + 1);
    }
    return 0;
}

int world_map_load(const char *path)
{
    static char ground[GRID_HEIGHT][GRID_WIDTH + 1], blocked[GRID_HEIGHT][GRID_WIDTH + 1];
    static char assembly[GRID_HEIGHT][GRID_WIDTH + 1], zones[GRID_HEIGHT][GRID_WIDTH + 1];
    static uint8_t taken[GRID_WIDTH][GRID_HEIGHT];
    char word[32];
    int version = 0, w = 0, h = 0, n = 0, qx = 0, qy = 0, magnitude = 0;
    FILE *f = fopen(path, "r");

    if(f == NULL)
        return bad(NULL, path, "cannot be opened");
    memset(&s_map, 0, sizeof(s_map));
    memset(taken, 0, sizeof(taken));
    if(fscanf(f, " RESCUENET-MAP %d", &version) != 1 || version != 1)
        return bad(f, path, "not a RESCUENET-MAP 1 file");
    if(fscanf(f, " name %63s", s_map.name) != 1 || strspn(s_map.name, "abcdefghijklmnopqrstuvwxyz0123456789_-") != strlen(s_map.name))
        return bad(f, path, "name: lower-case letters, digits, _ and - only");
    if(fscanf(f, " grid %d %d", &w, &h) != 2 || w != GRID_WIDTH || h != GRID_HEIGHT)
        return bad(f, path, "grid does not match the simulator's");
    if(fscanf(f, " quake %d %d %d", &qx, &qy, &magnitude) != 3 || qx < -32000 || qx > 32000 || qy < -32000 || qy > 32000 ||
       magnitude < 0 || magnitude > 100)
        return bad(f, path, "quake: X Y MAGNITUDE_X10");
    s_map.epicenter_x = (int16_t)qx;
    s_map.epicenter_y = (int16_t)qy;
    s_map.magnitude_x10 = (uint8_t)magnitude;
    if(read_rows(f, "ground", ".:~1234abcd", ground) || read_rows(f, "blocked", ".#", blocked) ||
       read_rows(f, "assembly", ".+", assembly) || read_rows(f, "zones", "0123456789", zones))
        return bad(f, path, "ground, blocked, assembly or zones: 36 rows of 36 allowed characters each");
    for(int y = 0; y < GRID_HEIGHT; y++)
        for(int x = 0; x < GRID_WIDTH; x++)
        {
            char c = ground[y][x];
            s_map.water[x][y] = c == '~' || (c >= 'a' && c <= 'd');
            s_map.cut_off[x][y] = c == ':';
            s_map.road[x][y] = (uint8_t)(c >= '1' && c <= '4' ? c - '0' : c >= 'a' && c <= 'd' ? c - 'a' + 1 : 0);
            s_map.blocked[x][y] = blocked[y][x] == '#';
            s_map.assembly[x][y] = assembly[y][x] == '+';
            s_map.zone[x][y] = (uint8_t)(zones[y][x] - '0');
            if(s_map.blocked[x][y] && !s_map.road[x][y])
                return bad(f, path, "a blocked cell that is not a road");
            if(s_map.assembly[x][y] && (s_map.road[x][y] || s_map.water[x][y] || s_map.cut_off[x][y]))
                return bad(f, path, "an assembly point on a road, in the water or cut off");
        }
    if(fscanf(f, "%31s", word) != 1 || strcmp(word, "centres") != 0)
        return bad(f, path, "centres missing");
    for(int i = 0; i < NUM_DISTRICT_TYPES; i++)
    {
        int cx, cy;
        if(fscanf(f, "%d %d", &cx, &cy) != 2 || cx < 0 || cy < 0 || cx >= GRID_WIDTH || cy >= GRID_HEIGHT ||
           s_map.zone[cx][cy] != i || s_map.cut_off[cx][cy] || (s_map.water[cx][cy] && !s_map.road[cx][cy]))
            return bad(f, path, "centres: ten dry cells, each inside its own zone");
        s_map.zone_x[i] = (int16_t)cx;
        s_map.zone_y[i] = (int16_t)cy;
    }
    if(fscanf(f, " buildings %d", &n) != 1 || n < 1 || n > MAX_ENV_BUILDINGS)
        return bad(f, path, "buildings: between 1 and the simulator's limit");
    for(int i = 0; i < n; i++)
    {
        int bx, by, bw, bh, floors, damage, count;
        if(fscanf(f, "%d %d %d %d %d %d %d", &bx, &by, &bw, &bh, &floors, &damage, &count) != 7 || bx < 0 || by < 0 || bw < 1 || bh < 1 ||
           bw > 15 || bh > 15 || bx + bw > GRID_WIDTH || by + bh > GRID_HEIGHT || floors < 1 || floors > 60 || damage < 0 ||
           damage > ENV_DAMAGE_DESTROYED || count < 0 || count > 255)
            return bad(f, path, "a building line is out of range");
        for(int x = bx; x < bx + bw; x++)
            for(int y = by; y < by + bh; y++)
            {
                if(taken[x][y] || s_map.road[x][y] || s_map.water[x][y] || s_map.cut_off[x][y] || s_map.assembly[x][y])
                    return bad(f, path, "a building on a road, water, cut-off land, an assembly point or another building");
                taken[x][y] = 1;
            }
        s_map.buildings[i] = (EnvironmentMapBuilding_t){(int16_t)bx, (int16_t)by, (uint8_t)bw, (uint8_t)bh,
                                                        (uint8_t)floors, (uint8_t)damage, (uint8_t)count};
    }
    s_map.building_count = (uint16_t)n;
    if(fscanf(f, "%31s", word) != 1 || strcmp(word, "end") != 0)
        return bad(f, path, "does not finish with 'end' (cut short?)");
    fclose(f);
    environment_use_map(&s_map);
    return 0;
}
