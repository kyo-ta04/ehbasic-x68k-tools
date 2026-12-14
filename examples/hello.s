	.text
start:
	pea	msg(pc)
	dc.w	$ff09
	addq.l	#4,sp
	dc.w	$ff00
msg:
	.dc.b	'Hello, Human68k!',13,10,0
	.end	start
