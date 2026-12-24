; X * Y by repeated addition, result modulo 256 in r3 and on the display.
.equ X 13
.equ Y 11
        LDI r1, X
        LDI r2, Y
        LDI r3, 0
        LDI r4, 1
        TST r2
loop:   BZ  done
        ADD r3, r3, r1
        SUB r2, r2, r4      ; sets Z when r2 reaches 0
        JMP loop
done:   OUT r3
        HLT
