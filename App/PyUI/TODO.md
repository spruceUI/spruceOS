# TODO: a button press in one frame

The goal is that the frame a press leads to is ready within 16.7 ms. Times below are of a Miyoo
Mini Plus, the slowest device. Its GPU takes about 6 ms to fill the screen with the background and
the two bars, which `NextFrame` does ahead of the press.

## Load box art ahead

Moving to another game loads and decodes its box art before the frame is drawn, about 17 ms.

- Decode the images of the rows next to the selected one (one up, two down) on a background thread,
  as SDL surfaces. Only the drawing thread may turn them into textures.
- Keep a few, and drop them when the list changes: the Mini has about 100 MB of memory in all.
- A prototype of this worked. Fast scrolling still outruns it, so a row whose image is not ready
  must load it as now.

## Keep the built game list

Reopening a game list builds all its rows again, about 24 ms of the 66 ms it takes.

- Keep the built rows of the last few systems, by system and folder.
- Build them again when a game was played, renamed or deleted, box art was scraped, favourites or
  the sort order changed, or the ROM folder's modification time did. `RomsListManager` and the
  menus that change these need a look first: a list that is out of date is worse than a slow one.
- Not tried yet.

## Further away

- The first opening of a game list takes 116 to 168 ms, mostly reading the card.
- The systems grid keeps the Mini's GPU busy for about 12 ms, so it only gets below a frame by
  drawing just the cells that changed.
- Every press also wakes the CFW's button scripts (`getevent` with a shell loop for each). One
  reader for all of them would leave the menu more of the CPU.
