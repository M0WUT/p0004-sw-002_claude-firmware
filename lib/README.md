# GTE Core libraries

GTE Core's code is split into four PlatformIO libraries, one per kind of module. Every header is included as `gte/<file>.h`, whichever folder it is in. The exception is the IO Board models and their IO Expander register maps, in `src/io_boards/` ([#28](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues/28)), included as `io_boards/...`.

| Folder | Holds | Today |
|---|---|---|
| `drivers/` | Low-level drivers: talk to one piece of hardware, with no Config Parameters or Status Values. | I2C buses and devices, 24AA256UID EEPROM, Soft Keys, the TFT (SPI4, DMA, backlight), the W5500 (SPI2, sockets), the SD card (STM32SD), and `BlockDevice` |
| `helpers/` | Helpers: shared infrastructure used by every Service. Not Services, and no Config Parameters. | logging, time, the Service registry, the Board Helper (which IO Board and Instrument Board are fitted), config storage, watchdog, Fatal Errors, Error Codes, CRC-8, DHCP client, DNS and SNTP messages, `RecordRing` and CSV lines (for the Debug log and Application Logging) |
| `services/` | Services: the Service base class, Config Parameters and Status Values, Service ids, Core's own Services (CORE, NETWORK, DISPLAY, UI, STORAGE, USB_HOST, USB_DEVICE, SCPI, and OSS_LICENCES: open source components and their licences), and Core startup (`gte.h`). | `BaseService`, `CoreService`, `DisplayService` (the panel, LVGL task, Fatal Error screen), `UiService` (pages, legend, popups) and the UI state block, `NetworkService` (link, address, NTP, TCP sockets), `UsbDeviceService` (TinyUSB CDC and MSC), `UsbHostService` (the USB-A port and its stick), `StorageService` and `Volume` (filesystems, file API, PC Access, Format, the PC's two drives) and `LogFiles` (Debug log, Application Logging, boot folders), `ScpiService` (USB CDC and TCP 5025; with `ScpiParser`, Core's commands and the `scpi.h` API Applications register through), `OssLicencesService`, `gte::Start()` |
| `application_services/` | The base class for an Instrument's Application Service. Each Instrument's own Application Service lives in its Instrument repo. | `ApplicationService`, `ApplicationPage` (the Application's own LCD pages) |

`tinyusb/` is TinyUSB 0.21.0, vendored with one local fix (see its README); `include/tusb_config.h` configures it. The Vrekrer SCPI parser, STM32SD and FatFs are fetched by PlatformIO, pinned in `platformio.ini`; `include/ffconf_custom.h` configures FatFs, and `scripts/no_gpl_sd.py` leaves out STM32SD's GPL `SD.cpp`.

The libraries include each other in both directions (for example, Helpers report Fatal Errors through Core startup, and Services use the Helpers), so `platformio.ini` sets `lib_archive = no` to link their objects directly.
