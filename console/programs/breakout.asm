; Breakout for one player: K0 moves the paddle two pixels left, K1 right (K2 and K3 do the same).
; 21 bricks, each two pixels wide. The program halts when the last brick is gone or when the
; ball reaches the bottom row. RESET and START begin a new game.

.equ PADDLE 0xE5        ; leftmost of its four pixels, 16 * y + x
.equ BALL   0xA7
.equ UP     0xF1        ; -16 + 1
.equ UPLEFT 0xEF        ; -16 - 1
.equ FLIPY  0xE0        ; XOR on a velocity of +-16 +-1
.equ FLIPXY 0xFE

; r2 ball, r4 its velocity, r3 paddle, r5 bricks left, r1, r6 and r7 scratch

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
        ST  [r0], r4
        ST  [r6], r4
        LDI r1, 60
        ST  [r1], r4
        LDI r1, 62
        ST  [r1], r4
        LDI r5, 6           ; three rows of bricks, six bytes
        LDI r1, 8
        LDI r3, 1
bricks: ST  [r1], r4
        ADD r1, r1, r6
        SUB r5, r5, r3
        BZ  paddle
        JMP bricks

; -- as in pong.asm, address 34 keeps most wires quiet ----------------------------------------
        .org 34
loop:   MOVE r2, r2, r4
        BN  loop
event:  JK  keys

; -- the ball hits something at r1 -----------------------------------------------------------
hit:    ADD r1, r2, r4
        LDI r6, 16
        ADD r0, r1, r6
        BC  over            ; bottom row
        LDI r6, 15
        AND r7, r1, r6
        BZ  bounce          ; left wall
        SUB r7, r7, r6
        BZ  bounce          ; right wall
        LDI r6, 80
        SUB r0, r1, r6
        BC  spin
        LDI r6, 32
        SUB r0, r1, r6
        BC  brick
bounce: LDI r1, FLIPY
        XOR r4, r4, r1
        MOVE r2, r2, r4
        BN  loop
        BC  other
        JMP event
other:  LDI r1, FLIPXY      ; undo that and flip left-right
        XOR r4, r4, r1
        JMP loop            ; if that is blocked too, the next flip makes it both

brick:  ERASE r1, r0
        LDI r6, 255         ; the other half: columns 1 and 2, 3 and 4, ...
        ADD r1, r1, r6
        LDI r7, 1
        XOR r1, r1, r7
        ERASE r1, r7
        SUB r5, r5, r7
        BZ  over
        JMP bounce
over:   HLT

spin:   SUB r1, r1, r3      ; the paddle: its left half sends the ball left, its right half right
        LDI r6, 2
        SUB r0, r1, r6
        LDI r4, UP          ; leaves the flags alone
        BC  loop
        LDI r4, UPLEFT
        JMP loop

paddle: LDI r1, 56
        LDI r4, 0xE1        ; with the left wall
        ST  [r1], r4
        ADD r1, r1, r6
        LDI r4, 0x81        ; with the right wall
        ST  [r1], r4
        LDI r3, PADDLE
        LDI r5, 21
        LDI r2, BALL
        LDI r4, UP
        PLOT r2, r0
        JMP loop

; -- paddle, two pixels per press. JK jumps to `keys` + 8 * key. ---------------------------------
        .org 96
keys:   LDI r6, 255         ; left: light two pixels, unless the wall is there
        PLOT r3, r6
        BC  loop
        LDI r6, 254
        PLOT r3, r6
        LDI r7, 3
        ERASE r3, r7
        JMP left
        .org 104
right:  LDI r6, 4
        PLOT r3, r6
        BC  loop
        LDI r6, 5
        PLOT r3, r6
        ERASE r3, r0
        LDI r6, 1
        JMP right2
        .org 112
        JMP keys
left:   LDI r7, 2
        ERASE r3, r7
        ADD r3, r3, r6
        JMP loop
        .org 120
        JMP right
right2: ERASE r3, r6
        LDI r6, 2
        ADD r3, r3, r6
        JMP loop
