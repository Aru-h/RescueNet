#ifndef ENVIRONMENT_H
#define ENVIRONMENT_H

#include <stdint.h>
#include "mission_state.h"

#define MAX_ENV_BUILDINGS 256   /* laptop-only storage (the board never builds a world); was 192, which full cities reached */
#define MAX_ENV_NAV_NODES 1024
#define MAX_ENV_NAV_EDGES 4096
#define ENV_NO_BUILDING 0xFFFF
#define ENV_NO_ROAD 0xFFFF
#define ENV_NO_NAV_NODE 0xFFFF
#define ENV_DAMAGE_NONE 0
#define ENV_DAMAGE_MINOR 25
#define ENV_DAMAGE_MODERATE 50
#define ENV_DAMAGE_SEVERE 75
#define ENV_DAMAGE_DESTROYED 100

#define ENV_INCIDENT_BIT(type) (1u << (type))
#define ENV_HAZARD_FIRE (1u << 0)
#define ENV_HAZARD_GAS  (1u << 1)
#define ENV_HAZARD_COLLAPSE_RISK (1u << 2)
#define MAX_ENV_PENDING_HAZARDS 16

typedef enum {
    DISTRICT_RESCUE_BASE = 0,
    DISTRICT_RESIDENTIAL,
    DISTRICT_COMMERCIAL,
    DISTRICT_INDUSTRIAL,
    DISTRICT_MEDICAL,
    DISTRICT_GOVERNMENT,
    DISTRICT_EDUCATION,
    DISTRICT_MIXED_USE,
    DISTRICT_PARK,
    DISTRICT_WATERFRONT,
    NUM_DISTRICT_TYPES
} DistrictType_t;

typedef enum {
    ROAD_NONE = 0,
    ROAD_SERVICE,
    ROAD_LOCAL,
    ROAD_COLLECTOR,
    ROAD_ARTERIAL
} RoadClass_t;

typedef enum {
    BUILDING_NONE = 0,
    BUILDING_RESIDENTIAL,
    BUILDING_APARTMENT,
    BUILDING_COMMERCIAL,
    BUILDING_OFFICE,
    BUILDING_INDUSTRIAL,
    BUILDING_MEDICAL,
    BUILDING_CIVIC,
    BUILDING_EDUCATION,
    BUILDING_PARKING,
    BUILDING_UTILITY
} BuildingType_t;

typedef enum {
    INFRA_NONE = 0,
    INFRA_SAFE_ZONE,
    INFRA_GATEWAY,
    INFRA_BRIDGE,
    INFRA_INTERSECTION,
    INFRA_OPEN_SPACE,
    INFRA_UTILITY
} InfrastructureType_t;

typedef struct {
    uint8_t district;
    uint8_t road_class;
    uint16_t district_id;
    uint16_t road_id;
    uint16_t building_id;
    uint16_t nav_node_id;
    uint8_t infrastructure_type;
    uint8_t base_safety;
    uint8_t travel_cost;
    uint8_t navigable;
    uint8_t flood;
    uint8_t safe_zone_candidate;
    uint8_t terrain_elevation;
    uint8_t terrain_slope;
    uint8_t soil_condition;
    uint8_t road_capacity;
    uint8_t bridge;
    uint8_t district_density;
    uint8_t road_damage;
    uint8_t road_blocked;
    /* Fix 2: reference-count for concurrent environment fault injections.
     * env_fault_ref_count tracks how many active FAULT_CLASS_ENVIRONMENT
     * faults are targeting this cell right now (can be > 1 when different
     * teams each pick this cell as their chokepoint in the same tick).
     * env_fault_base_cost is the travel_cost snapshot taken once when
     * ref_count transitions 0→1: it is the only accurate pre-fault value,
     * since any snapshot taken while ref_count > 0 would capture an already-
     * elevated cost.  Together they let recover_environment_fault() restore
     * the true original cost when the last owner clears, rather than the
     * corrupted value the TOCTOU bug caused previously. */
    uint8_t env_fault_ref_count;
    uint8_t env_fault_base_cost;
    uint8_t infrastructure_damage;
    uint8_t hazard_flags;
    uint32_t spawned_incident_mask;
} EnvironmentCell_t;

typedef struct {
    uint16_t building_id;
    uint8_t building_type;
    uint8_t district;
    uint16_t district_id;
    int16_t loc_x;
    int16_t loc_y;
    uint8_t footprint;
    uint8_t footprint_width;
    uint8_t footprint_height;
    uint8_t height_m;
    uint8_t floors;
    uint8_t occupancy;
    uint8_t expected_civilians;
    uint8_t risk_level;
    uint8_t construction_quality;
    uint8_t collapse_resistance;
    uint8_t seismic_vulnerability;
    uint8_t fire_susceptibility;
    uint8_t gas_infrastructure;
    uint8_t electrical_infrastructure;
    uint8_t access_road_class;
    uint8_t access_count;
    uint8_t damage_state;
    uint8_t hazard_flags;
    uint32_t spawned_incident_mask;
} EnvironmentBuilding_t;

typedef struct {
    uint16_t node_id;
    int16_t x;
    int16_t y;
    uint8_t kind;
} EnvironmentNavNode_t;

typedef struct {
    uint16_t from_node;
    uint16_t to_node;
    uint16_t cost;
    uint8_t road_class;
    uint8_t blocked;
} EnvironmentNavEdge_t;

typedef struct {
    uint8_t fire_spread_enabled;
    uint8_t gas_escalation_enabled;
    uint8_t aftershock_enabled;
    uint8_t road_degradation_enabled;
    uint8_t fire_spread_interval_ticks;
    uint8_t gas_escalation_interval_ticks;
    uint8_t aftershock_interval_ticks;
    uint8_t road_degradation_interval_ticks;
    uint8_t fire_spread_probability;
    uint8_t gas_explosion_probability;
    uint8_t aftershock_collapse_probability;
    uint8_t road_degradation_amount;
} HazardPropagationConfig_t;

typedef struct {
    uint8_t occupied;
    uint8_t incident_type;
    int16_t loc_x;
    int16_t loc_y;
} EnvironmentHazardEvent_t;

typedef struct {
    uint32_t seed;
    uint8_t generated;
    uint8_t earthquake_applied;
    int16_t earthquake_epicenter_x;
    int16_t earthquake_epicenter_y;
    uint8_t earthquake_intensity;
    uint16_t district_count[NUM_DISTRICT_TYPES];
    uint16_t road_cell_count;
    uint16_t navigable_cell_count;
    uint16_t blocked_road_count;
    uint16_t damaged_infrastructure_count;
    uint16_t district_total;
    uint16_t bridge_count;
    uint16_t safe_zone_candidate_count;
    uint16_t nav_node_count;
    uint16_t nav_edge_count;
    uint8_t validation_passed;
    uint8_t connected_districts;
    uint32_t fire_spread_count;
    uint32_t gas_explosion_count;
    uint32_t aftershock_collapse_count;
    uint32_t road_degradation_count;
    uint16_t building_count;
    uint16_t damaged_building_count;
} EnvironmentSummary_t;

/*
 * World storage - the per-cell grid, buildings, road network and the
 * generation scratch arrays (about 105 KB) - exists only where the world
 * is built: the laptop. A board is never a world authority
 * (sim_start_seed_board() never calls generate_world()); it routes on
 * the laptop's map instead (mission_link.h section 5c), so on the board
 * targets this storage is compiled out and every function that would
 * read it answers exactly what the never-generated, all-zero grid used
 * to. Keyed on the µT-Kernel target macros because every real firmware
 * build must define one of them for the kernel's sys/machine.h. Any new
 * board-side use of g_environment is a compile error, not a silent read.
 */
#ifndef ENVIRONMENT_HAS_WORLD_STORAGE
#if defined(_PICO_RP2040_) || defined(_STM32CUBE_DISCOVERY_N657_)
#define ENVIRONMENT_HAS_WORLD_STORAGE 0
#else
#define ENVIRONMENT_HAS_WORLD_STORAGE 1
#endif
#endif

#if ENVIRONMENT_HAS_WORLD_STORAGE
/* A real place in place of the generated city (laptop --map=FILE, laptop/world_map.c): its roads, water, buildings,
 * damage and debris are taken as they are, and no road is ever carved to "repair" access - teams walk open ground. */
typedef struct {
    int16_t x, y;             /* top-left cell */
    uint8_t w, h;
    uint8_t floors;
    uint8_t damage;           /* 0-100, as damage_state */
    uint8_t count;            /* real buildings the block stands for */
} EnvironmentMapBuilding_t;

typedef struct {
    char name[64];
    uint8_t road[GRID_WIDTH][GRID_HEIGHT];        /* RoadClass_t; on a water cell: a bridge */
    uint8_t water[GRID_WIDTH][GRID_HEIGHT];
    uint8_t cut_off[GRID_WIDTH][GRID_HEIGHT];     /* dry land no team can reach in this sector */
    uint8_t blocked[GRID_WIDTH][GRID_HEIGHT];     /* road cells under debris */
    uint8_t assembly[GRID_WIDTH][GRID_HEIGHT];    /* open ground fit for an assembly point */
    uint8_t zone[GRID_WIDTH][GRID_HEIGHT];        /* search zone, 0 to NUM_DISTRICT_TYPES - 1 */
    int16_t zone_x[NUM_DISTRICT_TYPES], zone_y[NUM_DISTRICT_TYPES];
    int16_t epicenter_x, epicenter_y;             /* in this sector's cells; usually far outside it */
    uint8_t magnitude_x10;
    uint16_t building_count;
    EnvironmentMapBuilding_t buildings[MAX_ENV_BUILDINGS];
} EnvironmentMap_t;

/* The map every world generated from now on is built from; NULL (the default) generates the city. Not copied. */
void environment_use_map(const EnvironmentMap_t *map);
const EnvironmentMap_t *environment_map(void);

extern EnvironmentCell_t g_environment[GRID_WIDTH][GRID_HEIGHT];
extern EnvironmentBuilding_t g_environment_buildings[MAX_ENV_BUILDINGS];
#endif
extern EnvironmentSummary_t g_environment_summary;
extern HazardPropagationConfig_t g_hazard_config;

void generate_environment(uint32_t seed);
void environment_apply_earthquake(uint32_t seed);
void environment_validate_hazard_reachability(void);
uint8_t environment_cell_is_navigable(int x, int y);
uint8_t environment_cell_is_flood(int x, int y);
/* Where the next generated sector sits in the world, in cells; (0, 0), the default, is the home sector. */
void environment_set_world_offset(int32_t x, int32_t y);
uint8_t environment_cell_travel_cost(int x, int y);
uint8_t environment_cell_base_safety(int x, int y);
void environment_register_safe_zone(uint8_t safezone_id, int16_t x, int16_t y);
void environment_register_gateway(uint8_t gateway_id, int16_t x, int16_t y);
void environment_set_cell_operational_state(int x, int y, uint8_t travel_cost, uint8_t navigable, uint8_t road_blocked);
uint8_t environment_find_safe_zone_site(uint8_t index, uint8_t total, int16_t *x, int16_t *y);
uint8_t environment_find_gateway_site(uint8_t index, int16_t *x, int16_t *y);
uint8_t environment_find_incident_site(IncidentType_t type, int16_t *x, int16_t *y);
/* The building covering cell (x, y): returns 1 and fills building_id and
 * floors (>= 1), or 0 if the cell is not part of a building (always 0 on
 * a board, which has no world of its own). */
uint8_t environment_building_at(int x, int y, uint16_t *building_id, uint8_t *floors);
uint8_t environment_get_district_center(uint8_t district_id, int16_t *x, int16_t *y);
void environment_update_hazard_propagation(uint32_t tick);
uint8_t environment_pop_pending_hazard_event(IncidentType_t *type, int16_t *x, int16_t *y);
const char *environment_district_name(uint8_t district);
const char *environment_road_name(uint8_t road_class);

#endif
