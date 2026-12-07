/**
 * @file  vitamenu.c
 * @brief In-game "PS Vita options" menu (Start + Select), powered by menu-extras-vita.
 */

#include "vitamenu.h"
#include "config.h"
#include "vita_menu.h"

#include <psp2/ctrl.h>
#include <psp2/touch.h>
#include <string.h>

static const vita_menu_action_t s_menu_actions[ACT_COUNT] = {
    [ACT_UP]    = { "Move up",              SCE_CTRL_UP,       ACT_UP },
    [ACT_DOWN]  = { "Move down",            SCE_CTRL_DOWN,     ACT_DOWN },
    [ACT_LEFT]  = { "Move left",            SCE_CTRL_LEFT,     ACT_LEFT },
    [ACT_RIGHT] = { "Move right",           SCE_CTRL_RIGHT,    ACT_RIGHT },
    [ACT_OK]    = { "Attack / OK",          SCE_CTRL_CROSS,    ACT_OK },
    [ACT_BACK]  = { "Back / Cancel / Menu", SCE_CTRL_CIRCLE,   ACT_BACK },
    [ACT_SKIP]  = { "Skip / Special (#)",   SCE_CTRL_TRIANGLE, ACT_SKIP },
    [ACT_MAP]   = { "Map / Quick item",     SCE_CTRL_SQUARE,   ACT_MAP },
    [ACT_SAVE]  = { "Save",                 SCE_CTRL_LTRIGGER, ACT_SAVE },
};

static uint32_t s_prev_pad = 0;

static void sync_from_cfg(const vita_menu_config_t *cfg, void *ctx) {
    (void)ctx;
    if (!cfg) return;
    for (int i = 0; i < ACT_COUNT; i++)
        cfg_binds[i] = cfg->bindings[i];
    cfg_vbuttons_opacity = cfg->vbuttons_visible ? 100 : 0;
    cfg_fps = (cfg->game_speed == 3) ? 30 : 23;
    cfg_frameskip_off = cfg->frame_skip ? 0 : 1;
    cfg_lang = (cfg->lang >= 0 && cfg->lang < LANG_COUNT) ? cfg->lang : 0;
}

void vitamenu_init(void) {
    vita_menu_desc_t desc = {
        .game_title = "ZENONIA 4",
        .data_slug = "zenonia-4",
        .app_version = "01.00",
        .github_repo = "MetalSyntax/Zenonia4-vita",
        .base_w = 960,
        .base_h = 544,
        .capabilities = VITA_CAP_VBUTTONS | VITA_CAP_GAME_SPEED | VITA_CAP_FRAME_SKIP |
                        VITA_CAP_SHADER | VITA_CAP_FPS_COUNTER | VITA_CAP_POWER_PROFILE |
                        VITA_CAP_LANG | VITA_CAP_GITHUB_UPDATE | VITA_CAP_GITHUB_ISSUE,
        .actions = s_menu_actions,
        .num_actions = ACT_COUNT,
        .on_apply = sync_from_cfg,
        .user_ctx = NULL,
    };
    vita_menu_init(&desc);
    sync_from_cfg(vita_menu_get_config(), NULL);
}

int vitamenu_active(void) {
    return vita_menu_active();
}

void vitamenu_open(void) {
    SceCtrlData pad;
    sceCtrlPeekBufferPositive(0, &pad, 1);
    s_prev_pad = vita_menu_read_pad(&pad);
    vita_menu_open();
}

void vitamenu_close(void) {
    vita_menu_close();
    config_save();
}

void vitamenu_update(uint32_t held_unused, uint32_t pressed_unused) {
    (void)held_unused;
    (void)pressed_unused;
    if (!vita_menu_active()) return;

    SceCtrlData pad;
    SceTouchData touch;
    memset(&pad, 0, sizeof(pad));
    memset(&touch, 0, sizeof(touch));
    sceCtrlPeekBufferPositive(0, &pad, 1);
    if (sceTouchPeek(SCE_TOUCH_PORT_FRONT, &touch, 1) < 1)
        touch.reportNum = 0;

    uint32_t held = vita_menu_read_pad(&pad);
    uint32_t pressed = held & ~s_prev_pad;
    s_prev_pad = held;
    if (vita_menu_update(held, pressed, &touch)) {
        config_save();
    }
}

void vitamenu_draw(int screen_w, int screen_h) {
    (void)screen_w;
    (void)screen_h;
    vita_menu_render();
    vita_menu_mark_stable();
}
