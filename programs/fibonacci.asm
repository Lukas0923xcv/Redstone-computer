; Shows 0 1 1 2 3 5 8 ... 233, then halts.
        LDI r1, 0
        LDI r2, 1
loop:   OUT r1
        ADD r3, r1, r2      ; 144 + 233 is the first sum above 255
        BC  last
        MOV r1, r2
        MOV r2, r3
        JMP loop
last:   OUT r2
        HLT
