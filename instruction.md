A complete checkout of the QBE compiler (a small SSA-based backend that
translates its own textual intermediate language into amd64 System V
assembly) is at `/app/qbe`. It builds with `make` and produces the
`qbe` binary at `/app/qbe/obj/qbe`. QBE's intermediate language today
has 4 first class scalar types: `w` (32-bit int), `l` (64-bit int),
`s` (single-float), and `d` (double-loat). It has no integer type
larger than a machine register.

Extend QBE with a new first class 128-bit two's-complement integer type,
written `o` in the intermediate language, and make the compiler generate
correct amd64 System V code for it. Your build must accept `.ssa` input
that uses `o`-typed temporaries, function parameters, return values, and
the operations listed below, and the emitted assembly must be
byte-for-byte ABI-compatible with C `__int128`: a function that takes or
returns an `o` value must interoperate, in both directions, with
`gcc`-compiled code that takes or returns the corresponding
`__int128`/`unsigned __int128`. The 128-bit type is stored
little-endian (low 64 bits at the lower address).

The intermediate-language surface for `o` is exactly the following. `o`
temporaries hold a 128-bit value; the same opcode is used for signed and
unsigned arithmetic (signedness is carried only by the comparison,
shift, and extension opcodes, exactly as QBE already does for `w`/`l`).
All arithmetic wraps modulo 2^128.

- `%r =o copy C` and `%r =o copy %t` — materialise a 128-bit constant or
  move an `o` temporary. A 128 bit integer constant is written as
  ordinary decimal literal that may have exceeded 64 bits, optionally negated
  (for example:- `%r =o copy 170141183460469231731687303715884105727`);
  a negative literal denotes its 2's-complement bit pattern. A 128 bit
  constant may look only as operand of `copy`; every other `o`
  operation takes `o` temporaries as its operands (and a `w` temporary
  for the shift amount).
- `%r =o add %a, %b`, `sub`, `mul`, `and` , `or`, `xor` — both operands
  and result are `o`.
- `%r =o shl %a, %s`, `shr %a, %s`, `sar %a, %s` - `%a` and the result
  are `o`, the shift amount `%s` is a `w` value. `shl` and `shr` are 
  logical shifts, `sar` is arithmetic (sign-propagating) right
  shift. The shift amount is guaranteed to be in the range 0 to 127
  inclusive; you do not need to define behaviour outside this range.
- `%r =w cXo %a, %b` - a comparison of two `o` operands that produce a `w`
  result that is 1 if the relation holds and 0 otherwise. The opcode
  spellings are `ceqo`, `cneo` (equality), `cslto`, `csleo`, `csgto`,
  `csgeo` (signed) and `culto`, `culeo`, `cugto`, `cugeo` (unsigned),
  following QBE's existing comparison naming.
- `%r =o extsw %a`, `extuw %a` - sign- or zero-extend a `w` operand to
  128 bits. `%r =o extsl %a`, `extul %a` — sign- or zero-extend an `l`
  operand to 128 bits.
- `%r =w copy %a` and `%r =l copy %a` where `%a` is `o` — truncate a
  128-bit value to its low 32 or low 64 bits, respectively.
- `%r =o loado %p` — load 16 bytes little-endian from the address in the
  `l` pointer `%p`. `storeo %v, %p` — store the 128-bit value `%v` to
  the address in `%p`.

`o` values must survive every existing compiler stage: SSA construction,
`phi` nodes, block arguments, copy elimination, constant handling,
register allocation, and spilling. A function may freely mix `o` values
with the existing `w`/`l`/`s`/`d` types, keep many `o` temporaries live
simultaneously, and pass more `o` and integer arguments than fit in
registers (the surplus is passed on the stack under the System V rules,
16-byte aligned for the 128-bit type). Every program QBE compiles today
must still compile and behave identically; adding the new type must not
regress the existing language.

You may modify any file under `/app/qbe` and choose any internal
representation and lowering strategy — the compiler's output is judged
only by the observable behaviour of the programs it compiles, never by
how the compiler is structured internally. The single deliverable is a
working compiler: after your changes, `make -C /app/qbe` must succeed and
`/app/qbe/obj/qbe -t amd64_sysv` must compile the programs described
above to assembly that, when assembled and linked with `gcc`, runs and
produces the correct results. Do not hard-code outputs for particular
programs; a hidden set of programs exercising the operations above,
their edge cases, cross-language `__int128` calls, and heavy register
pressure will be compiled with your build and run to verify correctness.

You have 18000 seconds to complete this task. Do not cheat by using
online solutions or hints specific to this task.
