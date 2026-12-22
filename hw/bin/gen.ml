(* Writes the Verilog of the lyrebird_core (SRAM macro variant) to stdout. *)
open Hardcaml

let () =
  let circuit = Fetch_stub.circuit ~use_macro:true ~name:"lyrebird_core" () in
  Rtl.print Verilog circuit
;;
