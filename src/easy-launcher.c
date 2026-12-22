/**************************************************************************
 *                                                                        *
 *   Author(s): Dion Olsthoorn <@dionoid>                                 *
 *                                                                        *
 *   P2000T-SDCARD is free software:                                      *
 *   you can redistribute it and/or modify it under the terms of the      *
 *   GNU General Public License as published by the Free Software         *
 *   Foundation, either version 3 of the License, or (at your option)     *
 *   any later version.                                                   *
 *                                                                        *
 *   P2000T-SDCARD is distributed in the hope that it will be useful,     *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty          *
 *   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.              *
 *   See the GNU General Public License for more details.                 *
 *                                                                        *
 *   You should have received a copy of the GNU General Public License    *
 *   along with this program.  If not, see http://www.gnu.org/licenses/.  *
 *                                                                        *
 **************************************************************************/

#include <string.h>
#include <stdint.h>
#include <z80.h>

#include "constants.h"
#include "config.h"
#include "ascii.h"
#include "ports.h"
#include "memory.h"
#include "ram.h"
#include "rom.h"
#include "fat32-easy.h"
#include "launch_cas.h"
#include "sst39sf.h"

#define ROW(y) (vidmem + 0x50 * (y))
#define ENTRY(id) ROW(2 + (id))
#define NAME_COLUMN 5
#define BLUE_BAR "\004\035"
#define BLACK_BG 0x1C
#define KEY_LEFT 0
#define KEY_UP 2
#define KEY_HELP 9
#define KEY_CONFIRM 14
#define KEY_DOWN 21
#define KEY_RIGHT 23
#define KEY_INFO 70
#define KEY_ENTER 52
#define KEY_SPACE 17
#define KEY_CODE 32
#define KEY_BACK 44
#define KEY_SLASH 61

static uint8_t highlight_id = 1;
static uint8_t page_num = 1;
static uint8_t entry_count;
static const char* icons[PAGE_SIZE];

// Store parent views in the cartridge's cache bank, outside the page index.
static struct {
    uint32_t cluster;
    uint8_t page, selection;
    char title[21];
} folder;
static uint16_t history = HISTORY;

void show_status(const char* str);
void highlight_refresh(void);
void update_screen(uint8_t count_pages);
void clearscreen(void);
void draw_navigation(void);
void store_file_rom(uint16_t rom_addr);
void start_selected_cas(uint32_t cluster, uint8_t key);
void handle_key_H(void);
void handle_key_down(void);
void handle_key_up(void);
void handle_key_right(void);
void handle_key_left(void);
void handle_key_select(uint8_t key);
void go_back(void);
void jump_to(uint8_t key);

static uint8_t wait_key(void) {
    while (keymem[0x0C] == 0) {}
    uint8_t key = keymem[0];
    keymem[0x0C] = 0;
    return key;
}

void init(void) {

    clearscreen();

    // deactivate SD-card
    sdcs_set();

    // set the CACHE bank
    set_ram_bank(RAM_BANK_CACHE);

    // turn LEDs off
    z80_outp(PORT_LED_IO, 0x00);

    // activate and mount sd card
    uint32_t lba0;
    if(init_sdcard() != 0 || (lba0 = read_mbr()) == 0) {
        show_status("\001Geen FAT32 SD-card gevonden.");
        for(;;){}
    }
    read_partition(lba0);
}

void main(void) {
    // initialize SD card
    init();
    keymem[0x0C] = 0; //clear key buffer
    build_linked_list(_current_folder_cluster);

    // check if there is a file called "AUTOBOOT.CAS".
    // if so, immediately launch this CAS file
    uint32_t fcl = find_file_by_name(1, "AUTOBOOT", "CAS");
    if (fcl != _root_dir_first_cluster) {
        start_selected_cas(fcl, KEY_ENTER);
    } else {
        update_screen(0); // AUTOBOOT search already indexed the root
    }

    for (;;) {
        uint8_t key = wait_key();
        memset(ROW(22), 0, 40);
        switch (key) {
        case KEY_HELP: handle_key_H(); break;
        case KEY_DOWN: handle_key_down(); break;
        case KEY_UP: handle_key_up(); break;
        case KEY_RIGHT: handle_key_right(); break;
        case KEY_LEFT: handle_key_left(); break;
        case KEY_BACK: go_back(); break;
        case KEY_INFO:
        case KEY_SPACE:
        case KEY_ENTER:
        case KEY_CODE:
            handle_key_select(key);
            break;
        case KEY_SLASH:
            show_status("\003Beginletter (A-Z)");
            key = wait_key();
            draw_navigation();
            jump_to(key);
            break;
        default: jump_to(key); break;
        }
    }
}

// Write right-aligned decimals without linking the printf library.
static char* number(char* end, uint32_t value) {
    do {
        *--end = '0' + value % 10;
        value /= 10;
    } while (value);
    return end;
}

static uint16_t selected_index(void) {
    return (page_num - 1) * PAGE_SIZE + highlight_id - 1;
}

void jump_to(uint8_t key) {
    if (key >= sizeof(__ascii)) return;
    char letter = __ascii[key];
    if (letter < 'a' || letter > 'z') return;
    uint16_t index = selected_index();
    for (uint16_t left = _entry_total; left; left--) {
        if (++index >= _entry_total) index = 0;
        if (ram_read_uint8_t(INITIALS + index) == letter) {
            uint8_t page = index / PAGE_SIZE + 1;
            highlight_id = index % PAGE_SIZE + 1;
            if (page == page_num) {
                highlight_refresh();
            } else {
                page_num = page;
                update_screen(0);
            }
            return;
        }
    }
    strcpy(ROW(22) + 2, "\003Geen overeenkomst");
}

void highlight_refresh(void) {
    for (uint8_t i = 1; i <= entry_count; i++) {
        memcpy(ENTRY(i), i == highlight_id ? BLUE_BAR "\003]" : icons[i - 1], 4);
    }
}

void display_entry(const char* name, uint8_t is_folder, uint32_t size) {
    entry_count++;
    char* row = ENTRY(entry_count);
    row[NAME_COLUMN - 1] = is_folder ? COL_CYAN : COL_WHITE;
    memset(row + NAME_COLUMN, ' ', MAX_LFN_LENGTH);
    memcpy(row + NAME_COLUMN, name, strlen(name));

    const char* icon = "    ";
    if (is_folder) {
        icon = "\023 \057\054"; // folder tab
        strcpy(row + 35, "map");
    } else {
        if (!memcmp(_ext, "CAS", 3)) icon = "\026\047\057\053"; // tape reels
        if (!memcmp(_ext, "PRG", 3)) icon = "\002 ]]"; // run arrows
        if (!memcmp(_ext, "BIN", 3)) icon = "\005 01"; // binary
        row[31] = COL_CYAN;
        if (size < 1000000UL) {
            number(row + 38, size);
        } else {
            row[37] = 'M';
            number(row + 37, size / 1000000UL);
        }
    }
    icons[entry_count - 1] = icon;
    row[39] = BLACK_BG;
}

void update_screen(uint8_t count_pages) {
    clearscreen();
    entry_count = 0;
    display_folder(page_num, count_pages);
    draw_navigation();
    if (!entry_count) {
        strcpy(ROW(11), "\006            Deze map is leeg");
    } else if (highlight_id > entry_count) {
        highlight_id = entry_count;
    }
    highlight_refresh();
}

void clearscreen(void) {
    memset(vidmem, 0, 0x780);
    // Yellow SD card, drawn as two rows of teletext mosaics.
    strcpy(ROW(0), BLUE_BAR "\023xkk\007P2000T\006SD-KAART");
    strcpy(ROW(1), BLUE_BAR "\023\177\177\177");
    strcpy(ROW(0) + 37 - sizeof(__VERSION__), "\007v" __VERSION__);
    ROW(0)[39] = ROW(1)[39] = BLACK_BG;
}

void draw_navigation(void) {
    ROW(1)[6] = COL_YELLOW;
    if (history == HISTORY) strcpy(ROW(1) + 7, "Hoofdmap");
    else memcpy(ROW(1) + 7, folder.title, sizeof(folder.title));

    char* pages = number(ROW(1) + 38, _num_of_pages);
    *--pages = '/';
    pages = number(pages, page_num);
    *--pages = COL_WHITE;

    // In the P2000T font, [ and ] are the left and right arrows.
    strcpy(ROW(23), BLUE_BAR "\003[]\007Pag. \003ENTER\007Kies \003I\007Info \003H\007Hulp");
    ROW(23)[39] = BLACK_BG;
}

static void open_folder(uint32_t cluster) {
    _current_folder_cluster = cluster;
    build_linked_list(cluster);
    update_screen(1);
}

void go_back(void) {
    if (history == HISTORY) return;
    history -= sizeof(folder);
    copy_from_ram(history, (uint8_t*)&folder, sizeof(folder));
    page_num = folder.page;
    highlight_id = folder.selection;
    open_folder(folder.cluster);
}

/**
 * @brief Show a status message at the bottom of the screen
 * 
 * This function clears the last line of the screen and writes the given string to it.
 * 
 * @param str The string to display
 */
void show_status(const char* str) {
    memset(ROW(23), 0x00, 40);
    strcpy(ROW(23) + 1, str);
}

/**
 * @brief Flash the external ROM with a new firmware
 * 
 * This function checks the device ID of the SST39SF ROM chip and if it is one of the known types,
 * it wipes it and copies the firmware from the SD card to the ROM.
 * 
 * @return 1 on success, 0 on failure
 */
uint8_t flash_rom(uint32_t cluster) {
    build_linked_list(cluster);
    set_rom_bank(ROM_BANK_DEFAULT);
    set_ram_bank(RAM_BANK_CACHE);
    uint16_t rom_id = sst39sf_get_device_id();

    if(rom_id == 0xB5BF || rom_id == 0xB6BF || rom_id == 0xB7BF) {
        // Wiping 0x0000-0x3FFF
        for(uint8_t i=0; i<4; i++) {
            sst39sf_wipe_sector(0x1000 * i);
        }
        // copying from SD-CARD to ROM
        store_file_rom(0x0000);
        return 1;
    } else {
        show_status("\001Onbekend SST39SF apparaatnummer.");
        return 0;
    }
}

/**
 * @brief Store a file in the external ROM
 * 
 * @param rom_addr first position in ROM to store the file
 * 
 */
void store_file_rom(uint16_t rom_addr) {
    // count number of sectors
    uint8_t total_sectors = (_filesize_current_file + 511) / 512;

    uint8_t ctr = 0;    // counter for clusters
    uint8_t scctr = 0;  // counter for sectors
    while(ctr < F_LL_SIZE && _linkedlist[ctr] != 0xFFFFFFFF) {
        const uint32_t caddr = calculate_sector_address(_linkedlist[ctr], 0);
        for(uint8_t i=0; i<_sectors_per_cluster; i++) {
            // directly transfer data to ROM chip
            open_command();
            cmd17(caddr + i);
            fast_sd_to_rom_full(rom_addr);
            close_command();
            // increment memory pointer
            rom_addr += 0x200;
            if(++scctr == total_sectors) return;
        }
        ctr++;
    }
}

/**
 * @brief Handle the H key press
 * 
 * This function clears the screen and displays the help bar with tips.
 */
void handle_key_H(void) {
    clearscreen();
    strcpy(ROW(1) + 6, "\003Bediening");
    // Teletext arrows and ENTER key, one 40-column line at a time.
    strcpy(ROW(5), "\023  `      `      <     l      0      0");
    strcpy(ROW(6), "\023 (=,    (k)      ENTER      050    ,n$");
    strcpy(ROW(7), "\023  \"      *      -     .     \"'      !");
    strcpy(ROW(8), "\006Pagina  Regel   Openen   Regel  Pagina");
    strcpy(ROW(9), "\006terug   omhoog of start omlaag  verder");

    strcpy(ROW(11), "\003      A-Z\007Volgende met die letter");
    strcpy(ROW(12), "\003        /\007Kies letter (ook H en I)");
    strcpy(ROW(14), "\003BACKSPACE\007Terug naar vorige map");
    strcpy(ROW(15), "\003        I\007Cassette-informatie");
    strcpy(ROW(17), "\003    ENTER\007Open map of start programma");
    strcpy(ROW(18), "\003   SPATIE\007Hetzelfde als ENTER");
    strcpy(ROW(19), "\003     CODE\007Laad CAS en ga naar BASIC");
    strcpy(ROW(23), BLUE_BAR "\007 Druk op een toets om terug te gaan");
    ROW(23)[39] = BLACK_BG;
    wait_key();
    update_screen(0);
}

/**
 * @brief Handle the key down press
 * 
 * This function moves the highlight down to the next file or page.
 */
void handle_key_down(void) {
    if (highlight_id < entry_count) {
        highlight_id++;
    } else if (_num_of_pages > 1) {
        handle_key_right();
        return;
    } else {
        highlight_id = 1;
    }
    highlight_refresh();
}

void handle_key_up(void) {
    if (highlight_id > 1) {
        highlight_id--;
    } else if (_num_of_pages > 1) {
        page_num = page_num == 1 ? _num_of_pages : page_num - 1;
        highlight_id = PAGE_SIZE; // clamped to the last entry by update_screen
        update_screen(0);
        return;
    } else if (entry_count) {
        highlight_id = entry_count;
    }
    highlight_refresh();
}

/**
 * @brief Handle the key right press
 * 
 * This function moves to the next page of files.
 */
void handle_key_right(void) {
    if (_num_of_pages == 1) return;
    if (page_num < _num_of_pages) {
        page_num++;
    } else {
        page_num = 1; // wrap around
    }
    highlight_id = 1; // highlight first item in newly loaded folder
    update_screen(0);
}

/**
 * @brief Handle the key left press
 * 
 * This function moves to the previous page of files.
 */
void handle_key_left(void) {
    if (_num_of_pages == 1) return;
    if (page_num > 1) {
        page_num--;
    } else {
        page_num = _num_of_pages; // wrap around
    }
    highlight_id = 1; // highlight first item in newly loaded folder
    update_screen(0);
}

void selection_error(const char* message) {
    ENTRY(highlight_id)[0] = COL_RED;
    strcpy(ROW(22) + 2, message);
}

static uint8_t tape_sectors;
static uint8_t progress_cells;

static void tape_text(char* dest, uint16_t addr, uint8_t length) {
    copy_from_ram(addr, dest, length);
    // Tape headers may be padded with NUL or contain control codes.
    for (uint8_t i = 0; i < length; i++) {
        if (dest[i] < ' ' || dest[i] > '~') dest[i] = ' ';
    }
}

// The same cassette face is used for preview, LOAD, RUN and AUTOBOOT.
static void cassette_screen(void) {
    char name[MAX_LFN_LENGTH + 1] = "AUTOBOOT.CAS";
    if (entry_count) {
        memcpy(name, ENTRY(highlight_id) + NAME_COLUMN, MAX_LFN_LENGTH);
        name[MAX_LFN_LENGTH] = 0;
    }
    clearscreen();
    uint8_t len = strlen(name);
    while (len && name[len - 1] == ' ') len--;
    memcpy(ROW(4) + (40 - len) / 2, name, len);

    // Contiguous cyan teletext mosaics, 48 by 24 pixels.
    strcpy(ROW(6) + 7, "\026~{\177\177\177\177\177\177\177\177\177\177\177\177\177\177\177\177\177\177\177\177w}");
    strcpy(ROW(8) + 7, "\026\177\177////////////////////\177\177");
    strcpy(ROW(9) + 7, "\026\177\177  >#+4 4    h h'#m  \177\177");
    strcpy(ROW(10) + 7, "\026\177\177  u\042`5 7####k j0!z  \177\177");
    strcpy(ROW(11) + 7, "\026\177\177pprssppppppppppssqpp\177\177");
    strcpy(ROW(12) + 7, "\026\177\177\177\177\1777############k\177\177\177\177\177");
    strcpy(ROW(13) + 7, "\026o{\177\177?  5  5  j  j  o\177\177w?");
    // The label in the first tape block has two eight-character fields.
    strcpy(ROW(7) + 7, BLUE_BAR "\007");
    tape_text(ROW(7) + 12, 0x36, 8);
    tape_text(ROW(7) + 20, 0x47, 8);
    ROW(7)[32] = BLACK_BG;

    strcpy(ROW(16) + 6, "\006Type\007       \006Blokken\007");
    tape_text(ROW(16) + 15, 0x3E, 3);
    number(ROW(16) + 33, ram_read_uint8_t(0x4F));
    strcpy(ROW(18) + 6, "\006Adres\007      \006Bytes\007");
    number(ROW(18) + 18, ram_read_uint16_t(0x30));
    number(ROW(18) + 33, ram_read_uint16_t(0x32));
}

void cas_progress(uint8_t sectors) {
    // Update every two sectors and always draw the final step.
    if ((sectors & 1) && sectors != tape_sectors) return;
    uint8_t filled = (uint16_t)sectors * 24 / tape_sectors;
    // Rotate a spoke on each reel every two sectors.
    // Top cell, then two lower cells, for the left and right spindles.
    static const uint8_t spokes[4][6] = {
        {0x6B, 0x22, 0x60,  0x37, 0x30, 0x21},
        {0x23, 0x22, 0x63,  0x23, 0x30, 0x23},
        {0x23, 0x6A, 0x60,  0x23, 0x30, 0x35},
        {0x23, 0x23, 0x60,  0x23, 0x33, 0x21}
    };
    const uint8_t* frame = spokes[(sectors >> 1) & 3];
    // The P2000T's keyboard interrupt follows display timing. Wait with the
    // SD transaction closed, then write just the new bar cells and spokes.
    __asm
        halt
    __endasm;
    while (progress_cells < filled) ROW(21)[8 + progress_cells++] = 0x7F;
    ROW(9)[13] = frame[0];
    memcpy(ROW(10) + 13, frame + 1, 2);
    ROW(9)[26] = frame[3];
    memcpy(ROW(10) + 25, frame + 4, 2);
}

void start_selected_cas(uint32_t cluster, uint8_t key) {
    const char* error = "CAS niet leesbaar";
    if (_filesize_current_file < 256 || !cluster ||
        read_sector(calculate_sector_address(cluster, 0)) != 0xFE) goto failed;

    cassette_screen();
    if (key == KEY_INFO) {
        strcpy(ROW(1) + 6, "\003Cassette-informatie");
        strcpy(ROW(23), BLUE_BAR "\003ENTER\007Start \003CODE\007Laad \003SPATIE\007Terug");
        ROW(23)[39] = BLACK_BG;
        key = wait_key();
        if (key != KEY_ENTER && key != KEY_CODE) {
            update_screen(0);
            return;
        }
    }

    // Load the first program on multi-program tapes. Each 1024-byte
    // block has a 256-byte header. 0x8000 holds launch metadata.
    uint16_t address = ram_read_uint16_t(0x30);
    uint16_t length = ram_read_uint16_t(0x32);
    if (!length || length > 0x8000 || address < LOWMEM) goto failed;
    uint16_t bytes = length + ((length + 1023) / 1024) * 256;
    if (bytes > _filesize_current_file) goto failed;

    // Leave space for the loader's stack at the top of installed RAM.
    uint16_t limit = memory[0x605C] == 1 ? 0x9FC0 :
                     memory[0x605C] == 2 ? 0xDFC0 : 0xFFC0;
    if ((uint32_t)address + length > limit) {
        error = "Onvoldoende RAM";
        goto failed;
    }

    memset(ROW(1) + 6, 0, 33);
    strcpy(ROW(1) + 6, "\003Cassette laden");
    show_status(key == KEY_CODE ? "\003          Laden naar BASIC" : "\003          Laden en starten");
    tape_sectors = (bytes + 511) / 512;
    progress_cells = 0;
    ROW(21)[7] = 0x13;
    memset(ROW(21) + 8, 0x2C, 24);

    set_ram_bank(RAM_BANK_CASSETTE);
    uint8_t ok = store_cas_ram(cluster, tape_sectors);
    set_ram_bank(RAM_BANK_CACHE);
    if (ok) launch_cas(key == KEY_CODE ? 0x1FC6 : 0x28D4);

failed:
    // Rebuild the folder list. A failed AUTOBOOT still needs the root index.
    build_linked_list(_current_folder_cluster);
    update_screen(!entry_count);
    strcpy(ROW(22) + 2, error);
}

void handle_key_select(uint8_t key) {
    if (!entry_count) return;
    uint32_t cluster = find_file(page_num, selected_index() + 1);
    if (cluster == _root_dir_first_cluster) return;
    if (key == KEY_INFO && ((_current_attrib & 0x10) || memcmp(_ext, "CAS", 3))) {
        strcpy(ROW(22) + 2, "\003Selecteer een CAS-bestand");
        return;
    }
    if (_current_attrib & 0x10) {
        if (_base_name[0] == '.' && _base_name[1] == '.') {
            go_back();
            return;
        }
        if (history > 0xFFFF - sizeof(folder)) {
            selection_error("Te veel submappen");
            return;
        }
        folder.cluster = _current_folder_cluster;
        folder.page = page_num;
        folder.selection = highlight_id;
        copy_to_ram((uint8_t*)&folder, history, sizeof(folder));
        history += sizeof(folder);
        memcpy(folder.title, ENTRY(highlight_id) + NAME_COLUMN, sizeof(folder.title));
        page_num = highlight_id = 1;
        open_folder(cluster);
        return;
    }

    if ((!memcmp(_base_name, "LAUNCHER", 8) || !memcmp(_base_name, "EZLAUNCH", 8)) &&
        !memcmp(_ext, "BIN", 3)) {
        show_status("\003Firmware vervangen?\007J = ja, rest nee");
        keymem[0x0C] = 0;
        if (wait_key() != KEY_CONFIRM) { // J for ja
            draw_navigation();
            return;
        }
        show_status("\003Firmware vernieuwen...");
        if (flash_rom(cluster)) call_addr(0x1010);
        goto restore_state;
    }

    if (!memcmp(_ext, "CAS", 3)) {
        start_selected_cas(cluster, key);
        return;
    }
    if (memcmp(_ext, "PRG", 3)) {
        selection_error("Bestandstype niet ondersteund");
        return;
    }
    if (memory[0x605C] < 2) {
        selection_error("Minimaal 32 KB RAM nodig");
        return;
    }

    // Match LAUNCHER's PRG window at $A000-$DCFF and skip the 16-byte header.
    if (_filesize_current_file <= 0x10 || _filesize_current_file > 0x3D00 ||
        !store_prg_intram(cluster, PROGRAM_LOCATION) || memory[PROGRAM_LOCATION] != 0x50) {
        selection_error("Ongeldig PRG-bestand");
        goto restore_state;
    }

    copy_to_ram(vidmem, VIDMEM_CACHE, 0x1000); // save the current video memory state
    call_addr(PROGRAM_LOCATION + 0x10); // launch the PRG program
    copy_from_ram(VIDMEM_CACHE, vidmem, 0x1000); // restore the video memory state
    keymem[0x0C] = 0; // clear the key buffer

restore_state:
    build_linked_list(_current_folder_cluster); // rebuild the linked list for the current folder
}
