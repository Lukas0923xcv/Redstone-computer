; Writes address XOR 0xA5 to all 32 bytes, then reads every byte back.
; Shows 32 if all of them match, 255 at the first mismatch.
        LDI r1, 0           ; address
        LDI r2, 0xA5
        LDI r3, 32
        LDI r4, 1
write:  XOR r5, r1, r2
        ST  [r1], r5
        ADD r1, r1, r4
        CMP r1, r3
        BZ  check
        JMP write
check:  LDI r1, 0
read:   XOR r5, r1, r2
        LD  r6, [r1]
        CMP r5, r6
        BZ  match
        LDI r7, 255
        OUT r7
        HLT
match:  ADD r1, r1, r4
        CMP r1, r3
        BZ  done
        JMP read
done:   OUT r1
        HLT
