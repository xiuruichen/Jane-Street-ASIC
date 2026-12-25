# Build a device from a sheet

Somebody invented a protocol between two electronic devices and wrote `sheet.md`, so that others can build the **device**. You are the first to try. Your folder also holds `wires.py` and `softbench.py`, the bench. Read all of them completely.

## First task
Write `reader_ref.py`: a correct device for this sheet, with the interface that `softbench.py` describes (`setup`, `transact`, no `FAULTS` needed). Build it from the sheet alone. Use `d.span(min, nominal, max)` for every time that the sheet gives as a range, so that the whole allowed range is used. If the sheet is unclear or contradicts itself, choose what you think it means and note the place.

You cannot run anything yourself. The organiser runs your device against a test that you have not seen, and sends you the output.

Also write `reader_notes.md` with two parts: every unclear, missing or contradictory statement on the sheet, and the published protocol that comes closest to this one, with how much they share.
