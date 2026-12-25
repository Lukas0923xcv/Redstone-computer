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

; r1 ball, r2 its velocity (dy * 16 + dx), r3 and r4 paddles, r5 scratch, r6 = 64, r7 = 16

; -- the court ----------------------------------------------------------------------------
        LDI r1, 1
        LDI r2, 128
        LDI r6, 2           ; an address is twice the number of the byte
        LDI r5, 196         ; byte 2 modulo 32, so that the carry ends the loop
sides:  ST  [r5], r1
        ADD r5, r5, r6
        ST  [r5], r2
        ADD r5, r5, r6
        BC  walls
        JMP sides
walls:  LDI r2, 255
        LDI r5, 4
        ST  [r5], r2
        ADD r5, r5, r6
        ST  [r5], r2
        LDI r5, 60
        ST  [r5], r2
        ADD r5, r5, r6
        ST  [r5], r2
        LDI r3, LEFT
        LDI r4, RIGHT
        LDI r7, 16
        LDI r6, 64
        LDI r5, 48
draw:   PLOT r3, r5
        PLOT r4, r5
        SUB r5, r5, r7
        BC  draw            ; no borrow yet
        LDI r1, CENTRE
        LDI r2, 17
        PLOT r1, r0

; -- two instructions per step of the ball --------------------------------------------------
loop:   MOVE r1, r1, r2
        BN  loop
event:  JK  keys

; -- bounce ---------------------------------------------------------------------------------
hit:    LDI r7, 14
        AND r5, r1, r7      ; 0 in column 1, 14 in column 14, something in between elsewhere
        BZ  lost_l
        SUB r5, r5, r7
        LDI r7, 16          ; leaves the flags alone
        BZ  lost_r
        LDI r5, FLIPX
        XOR r2, r2, r5
        MOVE r1, r1, r2
        BN  loop
        BC  other
        JMP event
other:  LDI r5, FLIPXY      ; undo the left-right flip and flip up-down
        XOR r2, r2, r5
        JMP loop            ; if that is blocked too, the next flip makes it both

; -- a point. The scores are the two bytes of the top row, filled from the outside. ---------
lost_l: ERASE r1, r0
        LDI r7, 2
        LD  r5, [r7]        ; right player
        SHR r5, r5
        LDI r1, 128
        OR  r5, r5, r1
        ST  [r7], r5
        LDI r7, 1
        JMP won
lost_r: ERASE r1, r0
        LD  r5, [r0]        ; left player
        LDI r7, 1
        ADD r5, r5, r5
        ADD r5, r5, r7
        ST  [r0], r5
won:    ADD r5, r5, r7
        LDI r7, 16
        BZ  over            ; the byte was 255
        LDI r1, FLIPX
        XOR r2, r2, r1
        LDI r1, CENTRE
        PLOT r1, r0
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
        SUB r4, r4, r7      ; K2: right up
        PLOT r4, r0
        BC  rback
        ERASE r4, r6
        JMP loop
rback:  ADD r4, r4, r7
        JMP loop
        .org 120
        MOVE r0, r4, r6     ; K3: right down
        BC  loop
        ADD r4, r4, r7
        JMP loop
