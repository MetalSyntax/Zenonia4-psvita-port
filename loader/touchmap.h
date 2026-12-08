#ifndef TOUCHMAP_H
#define TOUCHMAP_H

#include <stdint.h>
#include <psp2/touch.h>

#define TOUCHMAP_BTN_COUNT 8

typedef struct {
    const char *name;
    const char *short_name;
    uint32_t btn_mask;
    int enabled;
    int x;
    int y;
} touchmap_entry_t;

void touchmap_init(void);
void touchmap_save(void);

int touchmap_active(void);
void touchmap_open(void);
void touchmap_close(void);

void touchmap_update(uint32_t pad_buttons, uint32_t pressed, const SceTouchData *touch);
void touchmap_draw(void);

/** Returns a bitmask of physical Vita buttons that are currently overridden by touchmap. */
uint32_t touchmap_overridden_mask(void);

/** Looks up the mapped touch point for a given physical button mask. Returns 1 if mapped. */
int touchmap_get_point(int index, uint32_t *out_mask, int *out_x, int *out_y);

#endif
