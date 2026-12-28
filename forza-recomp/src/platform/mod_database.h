// forza - whether a loaded mod adds a database patch (media/db/patch/*.slt).
#pragma once

namespace forza {

// True once InstallMods has put a mod's database patch into the game's files.
bool ModsAddDatabasePatch();

}  // namespace forza
