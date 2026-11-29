# Board Identity

The write-protected record on an IO Board or Instrument Board, programmed in factory test and only ever read by GTE. Decided in [The IO Board interface](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues/13).

Each Board has an I2C EEPROM with 8-bit register addresses on the internal bus (I2C4): the IO Board's at **0x51**, the Instrument Board's at **0x52**. Use a **24AA025**-type part, whose address pins work. A plain 24AA02 ignores them and, from its datasheet as we remember it, answers at every address from 0x50 to 0x57, clashing with the config EEPROM at 0x50 (check before the Boards are designed: [#61](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues/61)).

The record is 12 bytes at address 0. Multi-byte values are little-endian.

| Address | Contents |
|---|---|
| `0x00`-`0x02` | `"GIO"` |
| `0x03` | Format version: 1 |
| `0x04`-`0x05` | Model (uint16) |
| `0x06` | Hardware revision (uint8), from 1 |
| `0x07`-`0x0A` | Serial number (uint32) |
| `0x0B` | CRC-8 of the 11 bytes before it, as [config storage](eeprom.md) |

**IO Board models** belong to Core ([src/io_boards/io_board_models.h](../src/io_boards/io_board_models.h)): P0004-PCB-002 is **2**. **Instrument Board models** are defined by each Instrument; 65535 is reserved for the hardware tests. A model number is fixed once Boards have been programmed with it.
