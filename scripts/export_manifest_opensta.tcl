# ============================================================================
# Ṛta — OpenSTA Netlist Manifest Exporter
# ============================================================================
# Exports a lightweight structural + connectivity JSON manifest from a linked
# OpenSTA design for use with `rta check --netlist-manifest <manifest.json>`.
#
# Output schema (consumed by DesignContext.from_inventory):
#   top_module       : string
#   modules          : [string, ...]
#   ports            : [{"name": str, "direction": "input"|"output"|"inout",
#                        "msb": int|null, "lsb": int|null}, ...]
#   instances        : [{"path": str, "name": str, "module": str, "parent": str}, ...]
#   nets             : [{"name": str, "msb": int|null, "lsb": int|null}, ...]
#   pins             : ["inst_path/pin_name", ...]
#   module_port_dirs : {module_name: {port_name: "input"|"output"|"inout"}}
#   pin_nets         : {"inst_path/pin_name": [net_name, ...]}
#   net_pins         : {net_name: ["inst_path/pin_name", ...]}
#
# Usage (mode A — inside an existing OpenSTA session after link_design):
#   read_liberty stdcells.lib
#   read_verilog design.v
#   link_design my_top
#   source scripts/export_manifest_opensta.tcl
#   # Or specify output path:
#   #   set rta_manifest_out build/manifest.json
#   #   source scripts/export_manifest_opensta.tcl
#   # Or call the procedure directly:
#   #   set env(RTA_OPENSTA_NO_AUTORUN) 1
#   #   source scripts/export_manifest_opensta.tcl
#   #   rta_export_manifest build/manifest.json
#
# Usage (mode B — standalone batch invocation with env vars):
#   RTA_LIBERTY="stdcells.lib" RTA_VERILOG="design.v" RTA_TOP="my_top" \
#       sta -no_init -exit scripts/export_manifest_opensta.tcl manifest.json
#
# No external tcllib / json package is required.
# ============================================================================

namespace eval ::rta_manifest {
    # Pure-Tcl JSON string escaper (RFC 8259 compliant, no external packages).
    proc json_escape {str} {
        set out "\""
        set len [string length $str]
        for {set i 0} {$i < $len} {incr i} {
            set ch [string index $str $i]
            scan $ch %c code
            switch -exact -- $ch {
                "\"" { append out "\\\"" }
                "\\" { append out "\\\\" }
                "\b" { append out "\\b" }
                "\f" { append out "\\f" }
                "\n" { append out "\\n" }
                "\r" { append out "\\r" }
                "\t" { append out "\\t" }
                default {
                    if {$code < 32} {
                        append out [format "\\u%04x" $code]
                    } else {
                        append out $ch
                    }
                }
            }
        }
        append out "\""
        return $out
    }

    proc json_int_or_null {val} {
        if {$val eq "" || $val eq "null"} {
            return "null"
        }
        return [expr {int($val)}]
    }

    proc norm_dir {raw} {
        set d [string tolower [string trim $raw]]
        switch -exact -- $d {
            "in"            -
            "input"         { return "input" }
            "out"           -
            "output"        { return "output" }
            "inout"         -
            "bidir"         -
            "bidirect"      -
            "bidirectional" -
            "tristate"      { return "inout" }
            default         { return "" }
        }
    }

    proc split_bus_name {name} {
        if {[regexp {^(.*)\[(-?\d+)\]$} $name -> base idx]} {
            return [list $base [expr {int($idx)}]]
        }
        return [list $name ""]
    }

    proc obj_full_name {obj} {
        if {![catch {get_property $obj full_name} fname] && $fname ne ""} {
            return $fname
        }
        if {![catch {get_name $obj} gname] && $gname ne ""} {
            return $gname
        }
        return [string trim "$obj"]
    }

    proc add_unique {var_name item} {
        upvar 1 $var_name dict_set
        dict set dict_set $item 1
    }

    proc update_bus_bounds {arr_name base idx} {
        upvar 1 $arr_name bounds
        if {$idx eq ""} {
            if {![info exists bounds($base)]} {
                set bounds($base) [list "" ""]
            }
            return
        }
        if {![info exists bounds($base)]} {
            set bounds($base) [list $idx $idx]
            return
        }
        lassign $bounds($base) cur_msb cur_lsb
        if {$cur_msb eq ""} {
            set bounds($base) [list $idx $idx]
        } else {
            if {$idx > $cur_msb} { set cur_msb $idx }
            if {$idx < $cur_lsb} { set cur_lsb $idx }
            set bounds($base) [list $cur_msb $cur_lsb]
        }
    }
}

proc rta_export_manifest {{out_path "netlist_manifest.json"}} {
    # Optional standalone bootstrap via environment variables if design not yet linked.
    set has_design 0
    if {![catch {current_design} cur_des] && $cur_des ne ""} {
        set has_design 1
    }
    if {!$has_design} {
        if {[info exists ::env(RTA_LIBERTY)] && $::env(RTA_LIBERTY) ne ""} {
            foreach lib [split $::env(RTA_LIBERTY) ":;"] {
                set lib [string trim $lib]
                if {$lib ne ""} { read_liberty $lib }
            }
        }
        if {[info exists ::env(RTA_VERILOG)] && $::env(RTA_VERILOG) ne ""} {
            foreach vf [split $::env(RTA_VERILOG) ":;"] {
                set vf [string trim $vf]
                if {$vf ne ""} { read_verilog $vf }
            }
        }
        if {[info exists ::env(RTA_TOP)] && $::env(RTA_TOP) ne ""} {
            link_design $::env(RTA_TOP)
        }
    }

    # Resolve top module name.
    set top_module ""
    if {![catch {current_design} cd] && $cd ne ""} {
        if {![catch {get_name $cd} cd_name] && $cd_name ne ""} {
            set top_module $cd_name
        } elseif {![catch {get_property $cd name} cd_prop] && $cd_prop ne ""} {
            set top_module $cd_prop
        } else {
            set top_module "$cd"
        }
    }
    if {$top_module eq "" && [info exists ::env(RTA_TOP)] && $::env(RTA_TOP) ne ""} {
        set top_module $::env(RTA_TOP)
    }
    if {$top_module eq ""} {
        error "rta_export_manifest: no linked design (run link_design or set RTA_TOP)"
    }

    # Track modules seen.
    array set modules_seen {}
    set modules_seen($top_module) 1

    # ── 1. Top-level ports ──────────────────────────────────────────────────
    array set port_bounds {}
    array set port_dirs {}
    set raw_ports {}
    catch {set raw_ports [get_ports *]}
    foreach p $raw_ports {
        set pname [::rta_manifest::obj_full_name $p]
        if {$pname eq ""} { continue }
        set raw_dir ""
        catch {set raw_dir [get_property $p direction]}
        set dir [::rta_manifest::norm_dir $raw_dir]
        if {$dir eq ""} { set dir "input" }

        lassign [::rta_manifest::split_bus_name $pname] base idx
        if {$idx eq ""} {
            set p_msb ""
            set p_lsb ""
            catch {
                if {[get_property $p is_bus]} {
                    set p_msb [get_property $p msb]
                    set p_lsb [get_property $p lsb]
                }
            }
            if {$p_msb ne "" && $p_lsb ne ""} {
                ::rta_manifest::update_bus_bounds port_bounds $base [expr {int($p_msb)}]
                ::rta_manifest::update_bus_bounds port_bounds $base [expr {int($p_lsb)}]
            } else {
                ::rta_manifest::update_bus_bounds port_bounds $base ""
            }
        } else {
            ::rta_manifest::update_bus_bounds port_bounds $base $idx
        }
        if {![info exists port_dirs($base)]} {
            set port_dirs($base) $dir
        } elseif {$port_dirs($base) ne $dir} {
            set port_dirs($base) "inout"
        }
    }

    # ── 2. Hierarchical instances (cells) ───────────────────────────────────
    array set inst_info {}
    set raw_cells {}
    catch {set raw_cells [get_cells -hierarchical *]}
    foreach c $raw_cells {
        set path [::rta_manifest::obj_full_name $c]
        if {$path eq ""} { continue }
        set mod_name ""
        catch {set mod_name [get_property $c ref_name]}
        if {$mod_name eq ""} {
            catch {set mod_name [get_property $c ref_lib_cell_name]}
        }
        set slash_idx [string last "/" $path]
        if {$slash_idx >= 0} {
            set parent [string range $path 0 [expr {$slash_idx - 1}]]
            set leaf [string range $path [expr {$slash_idx + 1}] end]
        } else {
            set parent ""
            set leaf $path
        }
        set inst_info($path) [list $leaf $mod_name $parent]
        if {$mod_name ne ""} {
            set modules_seen($mod_name) 1
        }
    }

    # ── 3. Hierarchical pins + pin->net connectivity ────────────────────────
    array set pins_seen {}
    set mod_port_dirs_dict [dict create]
    array set pin_nets_map {}
    array set net_pins_map {}
    array set net_bounds {}

    set raw_pins {}
    catch {set raw_pins [get_pins -hierarchical *]}
    foreach pin $raw_pins {
        set pin_full [::rta_manifest::obj_full_name $pin]
        if {$pin_full eq ""} { continue }
        set slash_idx [string last "/" $pin_full]
        if {$slash_idx < 0} { continue }
        set inst_path [string range $pin_full 0 [expr {$slash_idx - 1}]]
        set pin_leaf_raw [string range $pin_full [expr {$slash_idx + 1}] end]
        lassign [::rta_manifest::split_bus_name $pin_leaf_raw] pin_base _pin_idx
        set pin_norm "${inst_path}/${pin_base}"

        set pins_seen($pin_norm) 1

        # Record module_port_dirs entry using instance's module/ref_name.
        set raw_pdir ""
        catch {set raw_pdir [get_property $pin direction]}
        set pdir [::rta_manifest::norm_dir $raw_pdir]
        if {$pdir ne "" && [info exists inst_info($inst_path)]} {
            lassign $inst_info($inst_path) _leaf inst_mod _parent
            if {$inst_mod ne ""} {
                dict set mod_port_dirs_dict $inst_mod $pin_base $pdir
            }
        }

        # Query nets connected to this pin.
        set connected_nets {}
        catch {set connected_nets [get_nets -of_objects $pin]}
        foreach net $connected_nets {
            set net_full [::rta_manifest::obj_full_name $net]
            if {$net_full eq ""} { continue }
            lassign [::rta_manifest::split_bus_name $net_full] net_base net_idx
            ::rta_manifest::update_bus_bounds net_bounds $net_base $net_idx

            if {![info exists pin_nets_map($pin_norm)]} {
                set pin_nets_map($pin_norm) [dict create]
            }
            dict set pin_nets_map($pin_norm) $net_base 1

            if {![info exists net_pins_map($net_base)]} {
                set net_pins_map($net_base) [dict create]
            }
            dict set net_pins_map($net_base) $pin_norm 1
        }
    }

    # ── 4. Hierarchical nets + net->pin connectivity ────────────────────────
    set raw_nets {}
    catch {set raw_nets [get_nets -hierarchical *]}
    foreach net $raw_nets {
        set net_full [::rta_manifest::obj_full_name $net]
        if {$net_full eq ""} { continue }
        lassign [::rta_manifest::split_bus_name $net_full] net_base net_idx
        ::rta_manifest::update_bus_bounds net_bounds $net_base $net_idx

        set connected_pins {}
        catch {set connected_pins [get_pins -of_objects $net]}
        foreach pin $connected_pins {
            set pin_full [::rta_manifest::obj_full_name $pin]
            if {$pin_full eq ""} { continue }
            set slash_idx [string last "/" $pin_full]
            if {$slash_idx < 0} { continue }
            set inst_path [string range $pin_full 0 [expr {$slash_idx - 1}]]
            set pin_leaf_raw [string range $pin_full [expr {$slash_idx + 1}] end]
            lassign [::rta_manifest::split_bus_name $pin_leaf_raw] pin_base _pin_idx
            set pin_norm "${inst_path}/${pin_base}"

            set pins_seen($pin_norm) 1
            if {![info exists pin_nets_map($pin_norm)]} {
                set pin_nets_map($pin_norm) [dict create]
            }
            dict set pin_nets_map($pin_norm) $net_base 1

            if {![info exists net_pins_map($net_base)]} {
                set net_pins_map($net_base) [dict create]
            }
            dict set net_pins_map($net_base) $pin_norm 1
        }
    }

    # Record top-module port directions in module_port_dirs as well.
    foreach pname [array names port_dirs] {
        dict set mod_port_dirs_dict $top_module $pname $port_dirs($pname)
    }

    # ── 5. Serialize JSON manifest ──────────────────────────────────────────
    set out_dir [file dirname $out_path]
    if {$out_dir ne "" && $out_dir ne "."} {
        file mkdir $out_dir
    }
    set fh [open $out_path "w"]
    fconfigure $fh -encoding utf-8

    puts $fh "\{"
    puts $fh "  \"top_module\": [::rta_manifest::json_escape $top_module],"

    # modules
    set mod_list [lsort [array names modules_seen]]
    puts $fh "  \"modules\": \["
    set n_mods [llength $mod_list]
    for {set i 0} {$i < $n_mods} {incr i} {
        set comma [expr {$i + 1 < $n_mods ? "," : ""}]
        puts $fh "    [::rta_manifest::json_escape [lindex $mod_list $i]]$comma"
    }
    puts $fh "  \],"

    # ports
    set port_list [lsort [array names port_bounds]]
    puts $fh "  \"ports\": \["
    set n_ports [llength $port_list]
    for {set i 0} {$i < $n_ports} {incr i} {
        set pname [lindex $port_list $i]
        lassign $port_bounds($pname) msb lsb
        set pdir $port_dirs($pname)
        set comma [expr {$i + 1 < $n_ports ? "," : ""}]
        puts $fh "    \{\"name\": [::rta_manifest::json_escape $pname], \"direction\": [::rta_manifest::json_escape $pdir], \"msb\": [::rta_manifest::json_int_or_null $msb], \"lsb\": [::rta_manifest::json_int_or_null $lsb]\}$comma"
    }
    puts $fh "  \],"

    # instances
    set inst_list [lsort [array names inst_info]]
    puts $fh "  \"instances\": \["
    set n_insts [llength $inst_list]
    for {set i 0} {$i < $n_insts} {incr i} {
        set ipath [lindex $inst_list $i]
        lassign $inst_info($ipath) ileaf imod iparent
        set comma [expr {$i + 1 < $n_insts ? "," : ""}]
        puts $fh "    \{\"path\": [::rta_manifest::json_escape $ipath], \"name\": [::rta_manifest::json_escape $ileaf], \"module\": [::rta_manifest::json_escape $imod], \"parent\": [::rta_manifest::json_escape $iparent]\}$comma"
    }
    puts $fh "  \],"

    # nets
    set net_list [lsort [array names net_bounds]]
    puts $fh "  \"nets\": \["
    set n_nets [llength $net_list]
    for {set i 0} {$i < $n_nets} {incr i} {
        set nname [lindex $net_list $i]
        lassign $net_bounds($nname) msb lsb
        set comma [expr {$i + 1 < $n_nets ? "," : ""}]
        puts $fh "    \{\"name\": [::rta_manifest::json_escape $nname], \"msb\": [::rta_manifest::json_int_or_null $msb], \"lsb\": [::rta_manifest::json_int_or_null $lsb]\}$comma"
    }
    puts $fh "  \],"

    # pins
    set pin_list [lsort [array names pins_seen]]
    puts $fh "  \"pins\": \["
    set n_pins [llength $pin_list]
    for {set i 0} {$i < $n_pins} {incr i} {
        set comma [expr {$i + 1 < $n_pins ? "," : ""}]
        puts $fh "    [::rta_manifest::json_escape [lindex $pin_list $i]]$comma"
    }
    puts $fh "  \],"

    # module_port_dirs
    set mpd_mods [lsort [dict keys $mod_port_dirs_dict]]
    puts $fh "  \"module_port_dirs\": \{"
    set n_mpd [llength $mpd_mods]
    for {set i 0} {$i < $n_mpd} {incr i} {
        set mname [lindex $mpd_mods $i]
        set pdict [dict get $mod_port_dirs_dict $mname]
        set pairs {}
        foreach pname [lsort [dict keys $pdict]] {
            set pdir [dict get $pdict $pname]
            lappend pairs "[::rta_manifest::json_escape $pname]: [::rta_manifest::json_escape $pdir]"
        }
        set comma [expr {$i + 1 < $n_mpd ? "," : ""}]
        puts $fh "    [::rta_manifest::json_escape $mname]: \{[join $pairs ", "]\}$comma"
    }
    puts $fh "  \},"

    # pin_nets
    set pn_keys [lsort [array names pin_nets_map]]
    puts $fh "  \"pin_nets\": \{"
    set n_pn [llength $pn_keys]
    for {set i 0} {$i < $n_pn} {incr i} {
        set pkey [lindex $pn_keys $i]
        set nvals {}
        foreach nitem [lsort [dict keys $pin_nets_map($pkey)]] {
            lappend nvals [::rta_manifest::json_escape $nitem]
        }
        set comma [expr {$i + 1 < $n_pn ? "," : ""}]
        puts $fh "    [::rta_manifest::json_escape $pkey]: \[[join $nvals ", "]\]$comma"
    }
    puts $fh "  \},"

    # net_pins
    set np_keys [lsort [array names net_pins_map]]
    puts $fh "  \"net_pins\": \{"
    set n_np [llength $np_keys]
    for {set i 0} {$i < $n_np} {incr i} {
        set nkey [lindex $np_keys $i]
        set pvals {}
        foreach pitem [lsort [dict keys $net_pins_map($nkey)]] {
            lappend pvals [::rta_manifest::json_escape $pitem]
        }
        set comma [expr {$i + 1 < $n_np ? "," : ""}]
        puts $fh "    [::rta_manifest::json_escape $nkey]: \[[join $pvals ", "]\]$comma"
    }
    puts $fh "  \}"

    puts $fh "\}"
    close $fh
    return $out_path
}

# Auto-run unless explicitly disabled (e.g. when sourced for unit testing).
if {![info exists ::env(RTA_OPENSTA_NO_AUTORUN)] || $::env(RTA_OPENSTA_NO_AUTORUN) eq "0" || $::env(RTA_OPENSTA_NO_AUTORUN) eq ""} {
    set _rta_out "netlist_manifest.json"
    if {[info exists ::rta_manifest_out] && $::rta_manifest_out ne ""} {
        set _rta_out $::rta_manifest_out
    } elseif {[info exists ::env(RTA_MANIFEST_OUT)] && $::env(RTA_MANIFEST_OUT) ne ""} {
        set _rta_out $::env(RTA_MANIFEST_OUT)
    } elseif {[info exists ::argv] && [llength $::argv] > 0 && [lindex $::argv 0] ne ""} {
        set _rta_out [lindex $::argv 0]
    }
    rta_export_manifest $_rta_out
}
