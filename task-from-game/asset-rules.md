# What may go in the game

**Existing assets and animations are fine, from any site,** if their licence passes the test below. You don't have to make
everything yourself. The places named here are good starting points, not the only ones allowed.

## The test

The whole editable project is handed over, to us and to other companies who use it to test and train AI. So "free" and
"royalty-free" are not enough. Read the licence on the asset's own page before you download. All three have to be yes:

1. **May the files themselves be passed on,** not only a finished game made with them?
2. **May they be used commercially?**
3. **Is AI use left open?** The licence, the page and its tags don't forbid it.

If one is no, find another asset. If you can't tell, leave it out or ask us.

**If the maker just says "find me something",** these rules still hold, and the checking is your job, not theirs. Search the
places below first, then anywhere else. Open the asset's own page and read its licence: a search result, a list on another
site or your own memory doesn't count. Download from the maker's page, not from a copy on another site. Add its row to
`assets.md` as you add the asset, then tell them what you used and its licence. If they ask for something that fails, or
send you a file that does, say why and offer the closest one that passes.

## Licences

| Use it | Don't use it |
|---|---|
| CC0, or public domain stated by whoever made it | CC BY-NC (not commercial), CC BY-ND (no changes), CC BY-SA (share alike), GPL |
| CC BY 3.0 or 4.0, and OGA-BY, with the credit its maker asks for | "Royalty-free", "standard" or "free for games" licences that don't let you pass on the files. Most don't |
| SIL Open Font License, for fonts. Keep its licence file with the font | Anything marked NoAI, or for personal or editorial use only |
| MIT, BSD or Apache 2.0, for icons, shaders and code. Keep the licence file | Anything taken from another game, a film or a brand, whatever licence the uploader gave it |

Also fine:

- The content in the `Templates` and `Samples` folders that are installed with Unreal.
- MetaHumans made inside Unreal 5.6 or later, by someone who has accepted Epic's newest Unreal licence.
- Anything the maker made, or their scripts made (Blender, Python).

## Where to look

**One licence for the whole site, so the quickest to use:**

| For | Where | Licence |
|---|---|---|
| Characters | KayKit; MakeHuman and its Blender add-on MPFB, for realistic people. Extra clothes and hair made by other users each have their own licence | CC0 |
| Animations | Quaternius Universal Animation Library 1 and 2; KayKit Character Animations; Mesh2Motion | CC0 |
| Walking and running in 100 styles | 100STYLE, motion capture that has to be fitted to your character | CC BY |
| Props, buildings, vehicles, nature | Kenney, KayKit, Quaternius; The Base Mesh for plain shapes to build on | CC0 |
| Surfaces | Poly Haven, ambientCG, 3DTextures.me, TextureCan | CC0 |
| Skies and light | Poly Haven, ambientCG | CC0 |
| Sound effects | Kenney | CC0 |
| Music | Audionautix; Incompetech, under its Creative Commons option | CC BY |
| Icons | Game-icons.net (CC BY), Lucide and Tabler (MIT) | as shown |
| Fonts | Google Fonts: most are Open Font License, so check the one you pick | as shown |

**Quaternius is not all CC0 any more.** Newer kits can have its own licence, "QAL", which doesn't let you pass the files on.
Use a kit only if its page says CC0.

**Every item has its own licence, so check each one:**

| Where | What to choose |
|---|---|
| Sketchfab | Downloadable models marked CC0 or CC Attribution, with no NoAI tag |
| OpenGameArt | CC0, CC BY or OGA-BY. Good for sound and music too |
| Freesound | CC0 or Attribution, unless its uploader asks for no AI training |
| itch.io | Asset packs whose page says CC0 or CC BY |
| Poly Pizza, Blend Swap | Models marked CC0 or CC BY |
| BlenderKit | CC0 only, not its Royalty Free licence |
| Fab | Only items whose own page says CC BY |

## These look free but fail the test

- **From Epic:** Fab items under the Fab Standard License, free ones too; Megascans; Epic's sample projects and the Game
  Animation Sample; MetaHumans, clothes or hair downloaded from Fab.
- **Characters and animation:** Mixamo, and the Bandai Namco motion dataset.
- **Surfaces:** Textures.com, ShareTextures and FreePBR.
- **Sound:** 99Sounds.

**Ask us first** about anything made with an AI art or sound service.

## Keep a record

**Keep `assets.md`** in the project from the first day. One row for every asset that came from outside: name, link, maker,
licence, version, the day it was added, and where it is in the project. Put the credits there and in the game's own
credits. Save the licence file that came with it, or a copy of the licence page, in a `licences` folder: sites change their
terms, and the one that counts is the one you downloaded it under. The client refuses anything whose permission can't be
shown.

## Everything has to work offline

The AI model that gets the task has no internet. It can't search for an asset or download one, so whatever the game uses
has to be inside the project: models, textures, animations, sounds and fonts. Copy in what you use from Unreal's
`Templates` and `Samples` folders too. Only Unreal itself, with the plugins that are installed with it, is already there.
