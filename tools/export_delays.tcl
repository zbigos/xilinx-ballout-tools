# Export package trace delays for one part, for ballout's delays.csv.
#   vivado -mode batch -nojournal -nolog -source tools/export_delays.tcl -tclargs xcku035ffva1156
# Writes parts/<part>_delays.csv. The device must be installed in Vivado.
if {[llength $argv] != 1} {
    puts "ERROR: give one part, e.g. -tclargs xcku035ffva1156"
    exit 1
}
set want [string tolower [lindex $argv 0]]
set out [file join [file dirname [file dirname [file normalize [info script]]]] parts ${want}_delays.csv]

# Vivado spells parts xc7a100tfgg484-2 or xcku035-ffva1156-2-i. Any speed grade will do: the package is the same.
set part ""
foreach p [get_parts] {
    if {[string match "${want}*" [string map {- ""} [string tolower $p]]]} {
        set part $p
        break
    }
}
if {$part eq ""} {
    puts "ERROR: this Vivado has no part matching $want (is the device family installed?)"
    exit 1
}
link_design -part $part
write_csv -force $out
puts "wrote $out for $part"
