J2ME (Java ME) phone games run on the FreeJ2ME-Plus core, which is a wrapper
around a real Java runtime. Neither one ships with spruce - together they are
about 35MB to download - so both come from the Game Nursery.

To install:

  1. Open Game Nursery from the Apps menu. It needs WiFi.
  2. Pick J2ME, then FreeJ2ME.
  3. Let it download and install.

That puts the core and the Java runtime on the card, along with three free
games to start with: Bomber 2, jtris and Crossword Solver.

Until the runtime is installed, J2ME does not appear in the game list at all.
That is deliberate, not a fault.

Once it is installed, copy .jar or .kjx midlets into this folder.

These games were written for dozens of different phone screens. If a game is
cut off, squashed, or tiny, set Core Options > Phone Resolution to the size the
game expects - 176x208 and 240x320 cover most of them - and restart the game.
Core Options > Phone Key Layout does the same job for games that ignore the
controls: Nokia and Siemens layouts are the common ones.

Java is heavier than a normal emulator core, so expect a few seconds of black
screen while the runtime starts, and expect the Miyoo Mini to be slower at it
than everything else.

Most .jar games carry a small icon packed inside the .jar itself. To use it
as the game's picture, run the extraction action once: select any J2ME game,
press X, and choose "Extract jar icons". It needs no internet, takes a few
seconds for a whole folder, and writes each extracted icon into the Imgs
folder next to the games (following subfolders). Run it again whenever you
add new .jar files. It only ever adds missing pictures: a picture that is
already there - yours, or one from a gamelist - is never overwritten, and
you can delete or replace an extracted icon like any other picture in Imgs.

These packed icons are usually very small, so the extraction enlarges tiny
ones with a simple nearest-neighbour stretch to keep them readable in the
list; they are still small, soft pictures compared to proper cover art.

Savestate screenshots are ignored for .jar games in this system. The core has
no savestate support, so a savestate screenshot can be a black image, which
would otherwise cover the icon or the artwork. Any savestate files already on
your card are left exactly as they are.

A .jar with no embedded icon simply shows the usual placeholder picture.

Icon extraction currently works for .jar only. .jad and .kjx games get no
extracted icon; .kjx games still launch as before.
