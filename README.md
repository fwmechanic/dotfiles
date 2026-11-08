# dotfiles

chezmoi-managed dotfiles.

## Bootstrap

1. Install prerequisites:
   ```bash
   # Debian/Ubuntu
   sudo apt install age git curl bash-completion
   ```

   ```bash
   # Fedora
   sudo dnf install age git curl bash-completion
   ```

2. Restore `~/.config/chezmoi/key.txt` from password manager

   If restoring from a passphrase-encrypted backup:
   ```bash
   mkdir -p ~/.config/chezmoi
   age -d -o ~/.config/chezmoi/key.txt ~/downloads/key.txt.age
   chmod 600 ~/.config/chezmoi/key.txt
   ```

3. Install chezmoi and apply:
   ```bash
   sh -c "$(curl -fsLS get.chezmoi.io)" -- init --apply fwmechanic/dotfiles
   ```

4. When prompted "Is this a work machine?" answer accordingly.

5. Start a new login shell (or run `~/.local/bin/chezmoi` if chezmoi isn't in PATH yet):
   ```bash
   bash -l
   ```

6. fixup remote to use ssh:
   ```bash
   chezmoi cd  # OPENS A NEW SHELL
   chezmoi git -- remote set-url origin git@github-fwmechanic:fwmechanic/dotfiles.git
   ```

## Day-to-day usage

https://www.chezmoi.io/user-guide/daily-operations/

https://www.chezmoi.io/user-guide/frequently-asked-questions/usage/

## Git GUIs on 4K displays (Linux)

The Git GUI launchers apply a minimum 192-DPI Tk scale when the primary active
monitor is at least 3840 x 2160 (including portrait orientation). Lower
resolutions keep their existing scale, and an already larger scale is preserved.
The monitor query uses `xrandr --listactivemonitors`; if it fails or cannot be
parsed, scaling stays unchanged. Multiple 1080p monitors are checked individually.

`~/.local/bin/wish` routes Git's `git-gui`, `git-citool`, and `gitk` scripts through
`~/.local/share/git-tk-hidpi/launch.tcl`, and delegates other invocations to
`/usr/bin/wish` unchanged. The `~/.local/bin/gitk` launcher is also valid Tcl,
so Git GUI's history commands work when they launch it through wish directly.
This requires `/usr/bin/wish`, `/usr/bin/gitk`, and `~/.local/bin` before
`/usr/bin` in PATH. These launchers are excluded on non-Linux systems.

Launch `gitk` or `git gui` normally. Scaling is selected when the application
starts; restart it after changing the primary display or its resolution. It
does not follow a window between monitors. Saved font families and point sizes
are preserved, and existing Git GUI processes must be reopened to use the fix.
