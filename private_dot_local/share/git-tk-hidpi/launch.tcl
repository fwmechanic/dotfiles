# Scale Git's Tk applications at launch without changing saved font settings.
namespace eval ::git_tk_hidpi {
    proc monitor_dimensions {listing fallback} {
        set first {}
        foreach line [split $listing \n] {
            if {![regexp {^\s*\d+:\s+(\S+)\s+(\d+)/\d+x(\d+)/\d+[+-]\d+[+-]\d+} \
                    $line -> flags width height]} {
                continue
            }
            set dimensions [list $width $height]
            if {[string first * $flags] >= 0} {
                return $dimensions
            }
            if {$first eq {}} {
                set first $dimensions
            }
        }
        if {$first ne {}} {
            return $first
        }
        return $fallback
    }

    proc desired_scaling {width height current} {
        # Check one monitor, not the combined size of several 1080p monitors.
        # Accept portrait orientation too, and preserve an existing larger scale.
        if {max($width, $height) >= 3840 && min($width, $height) >= 2160} {
            return [expr {max($current, 192.0 / 72.0)}]
        }
        return $current
    }

    proc apply {} {
        if {[tk windowingsystem] ne {x11}} {
            return
        }
        if {[catch {exec xrandr --listactivemonitors} listing]} {
            return
        }
        lassign [monitor_dimensions $listing {0 0}] width height
        set current [tk scaling]
        set desired [desired_scaling $width $height $current]
        if {$desired > $current} {
            tk scaling $desired
        }
    }
}

::git_tk_hidpi::apply

# Restore the original script name and arguments, including Git's -- separator.
set argv0 [lindex $argv 0]
set argv [lrange $argv 1 end]
set argc [llength $argv]
source $argv0
