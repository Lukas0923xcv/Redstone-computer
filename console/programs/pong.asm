; Pong for two players. K0/K1 move the left paddle up/down, K2/K3 the right one.
; The first to score 8 points, counted by the lamps in the top row, wins.
;
; The ball bounces off anything that is lit. It tries its direction mirrored left-right,
; then up-down, then both. If it hits something while in column 1 or 14, it has passed a
; paddle and the other side scores.

.equ LEFT   0x71        ; paddles: position 16 * y + x of the top pixel
.equ RIGHT  0x7E
.equ CENTRE 0x87
.equ FLIPX  0x1E        ; XOR on a velocity of +-16 +-1
.equ FLIPXY 0xFE

; r2 ball, r4 its velocity (dy * 16 + dx), r3 and r5 paddles, r1 scratch, r6 = 64, r7 = 16

; -- the court ----------------------------------------------------------------------------
        LDI r2, 1
        LDI r4, 128
        LDI r6, 2           ; an address is twice the number of the byte
        LDI r1, 196         ; byte 2 modulo 32, so that the carry ends the loop
sides:  ST  [r1], r2
        ADD r1, r1, r6
        ST  [r1], r4
        ADD r1, r1, r6
        BC  walls
        JMP sides
walls:  LDI r4, 255
        LDI r1, 4
        ST  [r1], r4
        ADD r1, r1, r6
        ST  [r1], r4
        LDI r1, 60
        ST  [r1], r4
        ADD r1, r1, r6
        ST  [r1], r4
        LDI r3, LEFT
        LDI r5, RIGHT
        LDI r7, 16
        LDI r6, 64
        LDI r1, 48
draw:   PLOT r3, r1
        PLOT r5, r1
        SUB r1, r1, r7
        BC  draw            ; no borrow yet
        LDI r2, CENTRE
        LDI r4, 17
        PLOT r2, r0

; -- two instructions per step of the ball --------------------------------------------------
; At address 34 the two words differ only in the opcode and bit 0, and PC only in bit 0, so the
; registers and most wires stay quiet and the server has less to do.
        .org 34
loop:   MOVE r2, r2, r4
        BN  loop
event:  JK  keys

; -- bounce ---------------------------------------------------------------------------------
hit:    LDI r7, 14
        AND r1, r2, r7      ; 0 in column 1, 14 in column 14, something in between elsewhere
        BZ  lost_l
        SUB r1, r1, r7
        LDI r7, 16          ; leaves the flags alone
        BZ  lost_r
        LDI r1, FLIPX
        XOR r4, r4, r1
        MOVE r2, r2, r4
        BN  loop
        BC  other
        JMP event
other:  LDI r1, FLIPXY      ; undo the left-right flip and flip up-down
        XOR r4, r4, r1
        JMP loop            ; if that is blocked too, the next flip makes it both

; -- a point. The scores are the two bytes of the top row, filled from the outside. ---------
lost_l: ERASE r2, r0
        LDI r7, 2
        LD  r1, [r7]        ; right player
        SHR r1, r1
        LDI r2, 128
        OR  r1, r1, r2
        ST  [r7], r1
        LDI r7, 1
        JMP won
lost_r: ERASE r2, r0
        LD  r1, [r0]        ; left player
        LDI r7, 1
        ADD r1, r1, r1
        ADD r1, r1, r7
        ST  [r0], r1
won:    ADD r1, r1, r7
        LDI r7, 16
        BZ  over            ; the byte was 255
        LDI r2, FLIPX
        XOR r4, r4, r2
        LDI r2, CENTRE
        PLOT r2, r0
        JMP loop
over:   HLT

; -- paddles. JK jumps to `keys` + 8 * key. ---------------------------------------------------
        .org 96
keys:   SUB r3, r3, r7      ; K0: left up
        PLOT r3, r0
        BC  lback
        ERASE r3, r6
        JMP loop
lback:  ADD r3, r3, r7
        JMP loop
        .org 104
        MOVE r0, r3, r6     ; K1: left down
        BC  loop
        ADD r3, r3, r7
        JMP loop
        .org 112
        SUB r5, r5, r7      ; K2: right up
        PLOT r5, r0
        BC  rback
        ERASE r5, r6
        JMP loop
rback:  ADD r5, r5, r7
        JMP loop
        .org 120
        MOVE r0, r5, r6     ; K3: right down
        BC  loop
        ADD r5, r5, r7
        JMP loop
