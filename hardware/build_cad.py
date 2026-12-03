"""Rebuild the native CAD, wiring tables and connection manifest from the source profile."""
from pathlib import Path
import csv
import io
import json
import sys
import uuid

BASE = Path(__file__).resolve().parent
PINS = json.loads((BASE / 'pinmap.yaml').read_text())
MODULE = dict(zip([4,5,6,7,15,16,17,18,8,19,20,9,10,11,12,13,14,21,39,41,44,43],
                  [4,5,6,7,8,9,10,11,12,13,14,17,18,19,20,21,22,23,32,34,36,37]))
J1 = dict(zip([4,5,6,7,15,16,17,18,8,9,10,11,12,13,14],
              [4,5,6,7,8,9,10,11,12,15,16,17,18,19,20]))
J3 = {43:2,44:3,41:7,39:9,21:18,20:19,19:20}
PARTS = {}


def part(ref, title, pins, package='', position=(0,0), section=''):
    """Store all electrical endpoints, including explicit no-connects."""
    PARTS[ref] = (title, pins, package, position, section)


def connector(ref, value, nets, position, section):
    part(ref, value, {i: (net, net) for i, net in enumerate(nets, 1)},
         'PH' if len(nets) <= 6 else 'HDR', position, section)


def two(ref, value, a, b, package, position, section):
    part(ref, value, {1: ('1',a), 2: ('2',b)}, package, position, section)


def ic(ref, value, names, nets, pkg, pos, section):
    part(ref, value, dict(enumerate(zip(names.split(),nets.split()),1)),pkg,pos,section)


def uid(name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL,'electrathon/cad/'+name))


def q(value):
    return json.dumps(str(value), ensure_ascii=False)


P='Power and protection'
M='MCU, boot and USB'
A='Sensors and ADC'
S='Radio and storage'
g='GND'
p='3V3'
v='5V'
connector('J1','J_POWER', ['BATT_BRANCH',g], (56,53),P)
two('F1','Branch fuse review','BATT_BRANCH','FUSED','1206',(62,53),P)
two('D1','SS34 reverse diode','VIN_PROT','FUSED','SMA',(69,53),P)
two('D2','SMBJ18A TVS','VIN_PROT',g,'SMB',(75,49),P)
two('C1','10uF 50V','VIN_PROT',g,'1210',(77,54),P)
two('C2','220nF 50V','VIN_PROT',g,'0603',(79,56),P)
ic('U1','LMR33630ADDA','PGND VIN EN PG FB VCC BOOT SW EP',
   'GND VIN_PROT VIN_PROT POWER_GOOD FB BUCK_VCC BOOT SW GND','SOIC-EP',(83,55),P)
two('C3','100nF 16V','BOOT','SW','0603',(87,53),P)
two('C4','1uF 16V','BUCK_VCC',g,'0603',(87,57),P)
two('L1','8uH target','SW',v,'',(91,52),P)
for i in range(4):
    two(f'C{i+5}','22uF 16V',v,g,'1210',(97+i*4,52),P)
two('R1','100k 1%',v,'FB','0603',(90,59),P)
two('R2','24.9k 1%','FB',g,'0603',(93,59),P)
two('R3','100k',p,'POWER_GOOD','0603',(96,59),P)
ic('U2','TLV76733DGNR','OUT SNS NC GND EN GND NC IN EP',
   '3V3 3V3 NC GND 5V GND NC 5V GND','MSOP-EP',(108,58),P)
two('C9','4.7uF 16V',v,g,'0805',(105,61),P)
two('C10','10uF 10V',p,g,'0805',(113,61),P)
for i, net in enumerate(['VIN_PROT','5V','3V3','GND'],1):
    part(f'TP{i}',net,{1:(net,net)},'TP',(58+6*i,64),P)

module_pins = {i: (f'NC{i}', 'NC') for i in range(1,42)}
module_pins.update({1:(g,g),2:(p,p),3:('EN','CHIP_EN'),27:('IO0','BOOT0'),40:(g,g),41:('EP',g)})
module_pins.update({MODULE[gpio]:(f'IO{gpio}',net) for net,gpio in PINS.items()})
part('U3','ESP32-S3-WROOM-1-N8R8',module_pins,'WROOM',(95,122),M)
two('R4','10k',p,'CHIP_EN','0603',(82,116),M)
two('C11','1uF','CHIP_EN',g,'0603',(82,119),M)
two('R5','10k',p,'BOOT0','0603',(82,122),M)
two('C12','10uF',p,g,'0805',(82,125),M)
two('C13','100nF',p,g,'0603',(82,128),M)
connector('J2','J_BOOT',['CHIP_EN','BOOT0',g,'UART_TX','UART_RX'],(60,116),M)
connector('J3','J_USB_DATA_ONLY',['USB_DP','USB_DM',g],(60,128),M)
# USB connector/VBUS interface release is intentionally pending mechanical and backfeed review.
ic('U4','TPD2EUSB30DRTR','DP DM GND','USB_DP USB_DM GND','',(70,128),M)
two('R6','1k','STATUS_LED','LED_A','0603',(71,117),M)
two('D3','Status LED',g,'LED_A','0603',(71,120),M)
connector('J4','J_LEM',[v,g,'VOUT_LEM','VREF_LEM','OCD_LEM'],(61,75),A)
connector('J5','J_WHEEL',[p,g,'WHEEL_RAW'],(61,85),A)
connector('J6','J_TEMP',[p,g,'ONE_WIRE'],(61,95),A)
connector('J7','J_IMU1',[p,g,'SDA','SCL',g,'IMU1_INT'],(75,70),A)
connector('J8','J_IMU2',[p,g,'SDA','SCL',p,'IMU2_INT'],(91,70),A)
ic('U5','ADS1115IDGSR','ADDR ALERT GND AIN0 AIN1 AIN2 AIN3 VDD SDA SCL',
   'GND NC GND ADC_BATT ADC_OUT ADC_REF AIN3 3V3 SDA SCL','MSOP10',(80,85),A)
two('C14','100nF',p,g,'0603',(83,82),A)
for i, (src, node, top, bottom, cap) in enumerate([
    ('VIN_PROT','ADC_BATT','100k','15k','100nF'),
    ('VOUT_LEM','ADC_OUT','20k','30k','100nF'),
    ('VREF_LEM','ADC_REF','10k',None,'10nF'),
]):
    x=87+i*7
    two(f'R{7+i*2}',top,src,node,'0603',(x,78),A)
    if bottom:
        two(f'R{8+i*2}',bottom,node,g,'0603',(x,81),A)
    two(f'C{15+i}',cap,node,g,'0603',(x,84),A)
    ic(f'U{6+i}','BAT54S','A1 K2 K1_A2',f'GND 3V3 {node}','SOT23',(x,88),A)
part('TP5','AIN3',{1:('AIN3','AIN3')},'TP',(89,92),A)
part('TP6','LEM OCD',{1:('OCD_LEM','OCD_LEM')},'TP',(96,92),A)
two('R13','4.7k',p,'SDA','0603',(76,76),A)
two('R14','4.7k',p,'SCL','0603',(79,76),A)
two('R15','4.7k',p,'ONE_WIRE','0603',(70,95),A)
two('R16','4.7k',p,'WHEEL_RAW','0603',(68,84),A)
two('R17','1k','WHEEL_RAW','WHEEL','0603',(68,87),A)
two('C18','10nF','WHEEL',g,'0603',(68,90),A)
ic('U9','BAT54S','A1 K2 K1_A2','GND 3V3 WHEEL','SOT23',(73,89),A)
RADIO=['3V3','GND','RADIO_CS','SCK','MOSI','MISO','RADIO_RESET',
       'RADIO_BUSY','RADIO_RXEN','RADIO_TXEN','RADIO_IRQ']
connector('J9','J_RADIO_CARRIER',RADIO,(119,75),S)
two('C19','100nF',p,g,'0603',(115,75),S)
two('C20','47uF',p,g,'1210',(115,78),S)
# Passive 3.3 V carrier keeps the production socket and its mechanical retention independently reviewable.
connector('J10','J_SD_CARRIER',[p,g,'MOSI','MISO','SCK','SD_CS'],(129,90),S)
two('R18','10k',p,'RADIO_CS','0603',(124,80),S)
two('R19','10k',p,'SD_CS','0603',(123,90),S)
two('C21','47uF',p,g,'1210',(125,94),S)
two('C22','100nF',p,g,'0603',(129,94),S)


def footprint_id(pkg, count):
    # Selection is incorporated into the generated PCB. Verify land patterns and courtyard in KiCad.
    names={
        'WROOM':'RF_Module:ESP32-S3-WROOM-1',
        'SOIC-EP':'Package_SO:SOIC-8-1EP_3.9x4.9mm_P1.27mm',
        'MSOP-EP':'Package_SO:MSOP-8-1EP_3x3mm_P0.65mm',
        'MSOP10':'Package_SO:VSSOP-10_3x3mm_P0.5mm',
        'SMA':'Diode_SMD:D_SMA','SMB':'Diode_SMD:D_SMB','SOT23':'Package_TO_SOT_SMD:SOT-23',
        'TP':'TestPoint:TestPoint_Pad_D1.5mm',
        'PH':f'Connector_JST:JST_PH_B{count}B-PH-K_1x{count:02d}_P2.00mm_Vertical',
        'HDR':f'Connector_PinHeader_2.54mm:PinHeader_1x{count:02d}_P2.54mm_Vertical',
    }
    if pkg in ('0603','0805','1206','1210'):
        return 'Draft:TwoTerminal_'+pkg
    return names.get(pkg,'')


def schematic(name, title, groups):
    root=uid(name)
    definitions=[]
    placed=[]
    drawings=[]
    counters={}
    for ref,(value,pins,pkg,_,section) in groups.items():
        idx=counters.get(section,0)
        counters[section]=idx+1
        # Each section occupies a labeled band on A2. Keep the MCU at the left.
        band=[P,M,A,S].index(section)
        x=36+(idx%8)*67
        y=[36,144,235,360][band]+(idx//8)*32
        pin_items=list(pins.items())
        split=(len(pin_items)+1)//2 if len(pins)>16 else len(pin_items)
        height=max(split,len(pins)-split)*2.54
        lib='Draft:'+ref
        fp=footprint_id(pkg,len(pins))
        symbol_pins=[]
        for idx,(num,(label,net)) in enumerate(pin_items):
            right=idx>=split
            oy=(idx-split if right else idx)*2.54
            sx=12.7 if right else -12.7
            turning=180 if right else 0
            kind='no_connect' if net=='NC' else 'passive'
            symbol_pins.append(f'(pin {kind} line (at {sx} {-oy:.2f} {turning}) (length 2.54) '
                f'(name {q(label)} (effects (font (size 1 1)))) (number {q(num)} (effects (font (size 1 1)))))')
            start=x+sx
            end=start+(5.08 if right else -5.08)
            sy=y+oy
            if net=='NC':
                drawings.append(f'(no_connect (at {start:.2f} {sy:.2f}) (uuid "{uid(name+ref+str(num)+"nc")}"))')
                continue
            drawings.append(f'(wire (pts (xy {start:.2f} {sy:.2f}) (xy {end:.2f} {sy:.2f})) '
                            f'(stroke (width 0) (type default)) (uuid "{uid(name+ref+str(num)+"wire")}"))')
            angle=0 if right else 180
            drawings.append(f'(label {q(net)} (at {end:.2f} {sy:.2f} {angle}) '
                            f'(effects (font (size 1 1)) (justify left bottom)) (uuid "{uid(name+ref+str(num)+"label")}"))')
        prop=f'(property "Reference" {q(ref)} (at {x} {y-5.08:.2f} 0) (effects (font (size 1 1))))'
        prop+=f'(property "Value" {q(value)} (at {x} {y-2.8:.2f} 0) (effects (font (size 1 1))))'
        prop+=f'(property "Footprint" {q(fp)} (at {x} {y} 0) (effects (font (size 1 1)) hide))'
        definitions.append(f'(symbol {q(lib)} (pin_names (offset 0.5)) (exclude_from_sim no) '
            f'(in_bom yes) (on_board yes) {prop} '
            f'(symbol "{ref}_0_1" (rectangle (start -10.16 1.27) (end 10.16 {-height+1.27:.2f}) '
            f'(stroke (width 0.254) (type default)) (fill (type background)))) '
            f'(symbol "{ref}_1_1" {" ".join(symbol_pins)}))')
        pin_ids=' '.join(f'(pin {q(p)} (uuid "{uid(name+ref+str(p))}"))' for p in pins)
        placed.append(f'(symbol (lib_id {q(lib)}) (at {x} {y} 0) (unit 1) (in_bom yes) (on_board yes) '
            f'(dnp no) (uuid "{uid(name+ref)}") {prop} {pin_ids} '
            f'(instances (project {q(name)} (path "/{root}" (reference {q(ref)}) (unit 1)))))')
    headings='\n'.join(f'(text {q(section)} (at 22 {y} 0) (effects (font (size 2.54 2.54)) '
        f'(justify left)) (uuid "{uid(name+section)}"))' for section,y in
        [(P,24),(M,132),(A,223),(S,348)] if section in counters)
    library_text='\n'.join(definitions)
    drawing_text='\n'.join(drawings)
    placed_text='\n'.join(placed)
    return f'''(kicad_sch (version 20231120) (generator "eeschema")
(uuid "{root}") (paper "A2")
(title_block (title {q(title)}) (rev "DRAFT") (comment 1 "ENGINEERING DRAFT / DO NOT FABRICATE"))
(lib_symbols
{library_text}
)
{headings}
{drawing_text}
{placed_text}
(sheet_instances (path "/" (page "1")))
)
'''


def pads(pkg, count):
    """Yield (pin, x, y, width, height, drill). Draft land patterns require audit."""
    if pkg in ('PH','HDR'):
        pitch=2 if pkg=='PH' else 2.54
        return [(n,0,(n-1)*pitch,1.5,1.5,0.75) for n in range(1,count+1)]
    if pkg=='TP':
        return [(1,0,0,1.5,1.5,0)]
    if pkg=='WROOM':
        return ([(i,-8.75,7.49+(i-1)*1.27,1.5,0.9,0) for i in range(1,15)] +
                [(i,-7.62+(i-15)*1.27,25,0.9,1.5,0) for i in range(15,28)] +
                [(i,8.75,7.49+(40-i)*1.27,1.5,0.9,0) for i in range(28,41)] +
                [(41,0,16,3.7,3.7,0)])
    if pkg in ('SOIC-EP','MSOP-EP','MSOP10'):
        half,pitch,x,width,height={
            'SOIC-EP':(4,1.27,2.7,1.6,0.65),
            'MSOP-EP':(4,0.65,2.05,1.2,0.45),
            'MSOP10':(5,0.5,2.05,1.2,0.30),
        }[pkg]
        result=[(i,-x,(i-1-(half-1)/2)*pitch,width,height,0) for i in range(1,half+1)]
        result+=[(i,x,(2*half-i-(half-1)/2)*pitch,width,height,0) for i in range(half+1,2*half+1)]
        if pkg!='MSOP10':
            result.append((9,0,0,2.0 if pkg=='MSOP-EP' else 2.4,2.0 if pkg=='MSOP-EP' else 3.1,0))
        return result
    if pkg=='SOT23':
        return [(1,-1,-0.95,1,0.8,0),(2,-1,0.95,1,0.8,0),(3,1,0,1,0.8,0)]
    if pkg in ('SMA','SMB','0603','0805','1206','1210'):
        x,w,h={'SMA':(2,1.5,1.7),'SMB':(2.3,1.8,2.4),'0603':(0.75,0.8,0.85),
               '0805':(0.95,1,1.35),'1206':(1.45,1.4,1.8),'1210':(1.45,1.4,2.6)}[pkg]
        return [(1,-x,0,w,h,0),(2,x,0,w,h,0)]
    return []


def rect(x1,y1,x2,y2, layer):
    return f'(gr_rect (start {x1} {y1}) (end {x2} {y2}) (stroke (width 0.2) (type default)) (fill none) (layer "{layer}"))'


def polygon(x1,y1,x2,y2):
    return f'(polygon (pts (xy {x1} {y1}) (xy {x2} {y1}) (xy {x2} {y2}) (xy {x1} {y2})))'


def pcb():
    nets=sorted({net for _, pins, _, _, _ in PARTS.values() for _,net in pins.values() if net!='NC'})
    ids={n:i for i,n in enumerate(nets,1)}
    content=[f'(net {i} {q(n)})' for n,i in ids.items()]
    for ref,(value,pins,pkg,(x,y),_) in PARTS.items():
        if not pkg:
            continue
        fp=footprint_id(pkg,len(pins))
        content.append(f'(footprint {q(fp)} (layer "F.Cu") (at {x} {y}) '
                       f'(path "/{uid("ev_telemetry")}/{uid("ev_telemetry"+ref)}") '
                       f'(fp_text reference {q(ref)} (at 0 -2) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15)))) '
                       f'(fp_text value {q(value)} (at 0 -3) (layer "F.Fab") (effects (font (size 0.8 0.8) (thickness 0.12))))')
        for num,px,py,w,h,drill in pads(pkg,len(pins)):
            net=pins[num][1]
            drill_s=f'(drill {drill})' if drill else ''
            if drill:
                typ='thru_hole rect' if num==1 else 'thru_hole oval'
                layers='"*.Cu" "*.Mask"'
            else:
                typ='smd rect'
                layers='"F.Cu" "F.Paste" "F.Mask"'
            assignment=f'(net {ids[net]} {q(net)})' if net!='NC' else ''
            content.append(f'(pad {q(num)} {typ} (at {px:.3f} {py:.3f}) (size {w} {h}) '
                           f'{drill_s} (layers {layers}) {assignment})')
        content.append(')')
    for i,(x,y) in enumerate([(54,49),(133,49),(54,148),(133,148)],1):
        content.append(f'(footprint "MountingHole:MountingHole_3.2mm_M3" (layer "F.Cu") (at {x} {y}) '
                       f'(fp_text reference "H{i}" (at 0 -2) (layer "F.SilkS") '
                       '(effects (font (size 1 1) (thickness 0.15)))) '
                       '(pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2) (layers "*.Cu" "*.Mask")))')
    # The antenna is at local y=0 (top of the module). Place a copper keepout there;
    # use a plain perimeter until the finished enclosure fixes the edge orientation.
    content.append(rect(50,45,137,152,'Edge.Cuts'))
    content.append(f'''(zone (net {ids[g]}) (net_name "GND") (layer "B.Cu")
(hatch edge 0.5) (connect_pads (clearance 0.3)) (min_thickness 0.25)
(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.35)) {polygon(50.5,45.5,136.5,151.5)})''')
    content.append(f'''(zone (net 0) (net_name "") (layers "F.Cu" "B.Cu") (name "ESP antenna clear")
(hatch edge 0.5) (connect_pads (clearance 0)) (min_thickness 0.25)
(keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour not_allowed) (footprints allowed))
{polygon(84,105,106,129)})''')
    for x,y,label in [(75,47,'POWER'),(72,101,'SENSORS'),(123,67,'SPI RADIO'),(123,106,'DRAFT / DO NOT FABRICATE')]:
        content.append(f'(gr_text {q(label)} (at {x} {y}) (layer "F.SilkS") '
                       '(effects (font (size 1.2 1.2) (thickness 0.18))))')
    return '''(kicad_pcb (version 20240108) (generator "pcbnew")
(general (thickness 1.6)) (paper "A4")
(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (36 "B.SilkS" user "b.silkscreen")
(37 "F.SilkS" user "f.silkscreen") (38 "B.Mask" user) (39 "F.Mask" user)
(35 "F.Paste" user) (44 "Edge.Cuts" user) (49 "F.Fab" user))
(setup (pad_to_mask_clearance 0))
'''+'\n'.join(content)+'\n)\n'


def svg_board():
    from html import escape

    scene=['<rect x="50" y="45" width="87" height="107" rx="1" fill="#113b3d" stroke="#9ed1b4" stroke-width=".35"/>',
           '<rect x="84" y="105" width="22" height="24" fill="#9c512a" fill-opacity=".65"/>',
           '<text x="85" y="108" fill="white" font-size="1.8">Antenna keepout</text>']
    for x,y in [(54,49),(133,49),(54,148),(133,148)]:
        scene.append(f'<circle cx="{x}" cy="{y}" r="1.6" fill="#0a2022" stroke="#aebf9d" stroke-width=".2"/>')
    for ref,(value,pins,pkg,(x,y),_) in PARTS.items():
        if not pkg:
            scene.append(f'<text x="{x}" y="{y}" fill="#f2bd7d" font-size="1.6">{ref} pending</text>')
            continue
        for _,px,py,w,h,_ in pads(pkg,len(pins)):
            scene.append(f'<rect x="{x+px-w/2:.2f}" y="{y+py-h/2:.2f}" width="{w}" height="{h}" fill="#dbbf67"/>')
        scene.append(f'<text x="{x+0.7}" y="{y-0.9}" fill="white" font-size="1.6">{escape(ref)}</text>')
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="45 35 97 122" width="680" height="850">\n'
            '<rect x="45" y="35" width="97" height="122" fill="#0a2022"/>\n'
            '<text x="50" y="40" fill="white" font-size="2.8">Telemetry PCB placement draft</text>\n'
            '<text x="50" y="43" fill="#f2bd7d" font-size="1.8">UNROUTED / DO NOT FABRICATE</text>\n'
            +'\n'.join(scene)+'\n</svg>\n')


def svg_schematic(groups, title):
    from html import escape

    rows=[]
    for section in [P,M,A,S]:
        entries=[(ref,value,pins) for ref,(value,pins,_,_,group) in groups.items() if group==section]
        if entries:
            rows.append((section,entries))
    y=76
    elements=[]
    for section,entries in rows:
        elements.append(f'<text x="30" y="{y}" font-size="18" fill="#0b5652">{escape(section)}</text>')
        y+=15
        for index,(ref,value,pins) in enumerate(entries):
            x=30+(index%3)*360
            if index%3==0:
                pins_in_row=max(len(item[2]) for item in entries[index:index+3])
                height=32+13*pins_in_row
            elements.append(f'<rect x="{x}" y="{y}" width="338" height="{height-5}" rx="3" fill="#f1f6f4" stroke="#b5ccbf"/>')
            elements.append(f'<text x="{x+9}" y="{y+18}" font-size="13" font-weight="bold">{escape(ref+"  "+value)}</text>')
            for i,(num,(signal,net)) in enumerate(pins.items()):
                py=y+34+i*13
                elements.append(f'<text x="{x+10}" y="{py}" font-size="10">{num}  {escape(signal)}</text>'
                                f'<path d="M{x+128} {py-3}h25" stroke="#24806d"/>'
                                f'<text x="{x+159}" y="{py}" font-size="10">{escape(net)}</text>')
            if index%3==2 or index==len(entries)-1:
                y+=height
        y+=16
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 {y}" width="1100" height="{y}">'
            f'<rect width="1100" height="{y}" fill="white"/>'
            f'<g font-family="monospace" fill="#183a39"><text x="30" y="26" font-size="20">{escape(title)}</text>'
            '<text x="30" y="46" font-size="13">Named nets join matching labels. Engineering draft.</text>'
            +'\n'.join(elements)+'</g></svg>\n')


def receiver():
    gpio={net:number for net,number in PINS.items() if net in RADIO}
    left={1:('3V3','3V3'),22:('G','GND')}
    left.update({J1[pin]:(f'IO{pin}',net) for net,pin in gpio.items()})
    left={i:left.get(i,(f'Unused{i}','NC')) for i in range(1,23)}
    return {
        'J1':('DevKitC v1.1 header J1',left,'',(0,0),S),
        'J2':('J_RADIO_CARRIER',{i:(net,net) for i,net in enumerate(RADIO,1)},'',(0,0),S),
    }


def wiring():
    colors=['blue','violet','white','gray','yellow','orange','green']
    rows=[]
    for i,(net,pin) in enumerate(PINS.items()):
        hdr=f'J1-{J1[pin]}' if pin in J1 else f'J3-{J3[pin]}'
        mark={43:'TX',44:'RX'}.get(pin,str(pin))
        rows.append(f'| {net} | {pin} | {hdr}, label `{mark}` | {MODULE[pin]} | {colors[i%len(colors)]} |')
    pins_table='\n'.join(rows)
    connector_table='\n'.join(f'| {ref} / {value} | '+', '.join(f'{n} {signal}' for n,(signal,_) in pins.items())+' |'
                            for ref,(value,pins,_,_,_) in PARTS.items() if ref.startswith('J'))
    return f'''# Vehicle and pit wiring

DevKitC v1.1 pin numbering is from the Espressif header tables. Face the component
side and hold the antenna at the top. Locate printed `3V3` (J1 pin 1) and `G`
(J3 pin 1) near the antenna and confirm by silkscreen and continuity. Pin numbers
count down each header from its own pin 1. J1-22 is also ground. The pit receiver
uses the same SPI/radio GPIOs and is powered from the laptop over USB.

| Signal | GPIO | DevKitC header position and silkscreen | WROOM-1 pad | Suggested color |
|---|---:|---|---:|---|
{pins_table}

Reserve GPIO19/20 for native USB. GPIO0 is the BOOT strap (J3-14, WROOM pad 27).
Use black for ground, red for 3.3 V and separately marked red/white for 5 V.
Signals are 3.3 V logic unless marked analog or battery input.

## Draft vehicle connector pin numbers

| Connector | Pins in PCB pin order |
|---|---|
{connector_table}

On the draft board, start at square pin 1 and count along the connector.
Use the molded index/key and verify cable continuity from mating face to PCB.
The LEM sensor mating face numbering and the draft J4 numbering agree. J4 OCD
is a test point only. J5 output goes through the wheel conditioner to GPIO4.
J7 and J8 set AD0 low/high respectively. Pull-ups already fitted to breakouts
are in parallel with board pull-ups and must be counted in the rise-time budget.
The 11-pin radio header is a project carrier interface, with its own numbering.

## Views

- [Vehicle schematic connectivity](schematics/vehicle.svg)
- [Vehicle board placement](schematics/board.svg)
- [Receiver schematic connectivity](schematics/receiver.svg)
- [Receiver wiring and manufacturer pad names](../README.md#hardware)
- [Espressif DevKitC v1.1 header tables](https://documentation.espressif.com/api/resource/path/docs/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide_v1.1.html)
- [Espressif WROOM-1 module pads](https://documentation.espressif.com/esp32-s3-wroom-1_wroom-1u_datasheet_en.pdf)
'''


def outputs():
    manifest=io.StringIO()
    writer=csv.writer(manifest,lineterminator='\n')
    writer.writerow(['reference','component','pin','signal','net'])
    for ref,(value,pins,*_) in PARTS.items():
        for number,(signal,net) in pins.items():
            writer.writerow([ref,value,number,signal,net])
    project=json.dumps({'meta':{'filename':'ev_telemetry.kicad_pro','version':1}},indent=2)+'\n'
    return {
        BASE/'kicad/ev_telemetry.kicad_pro': project,
        BASE/'kicad/ev_telemetry.kicad_sch': schematic('ev_telemetry','Vehicle telemetry',PARTS),
        BASE/'kicad/ev_telemetry.kicad_pcb': pcb(),
        BASE/'kicad/ground_receiver/ground_receiver.kicad_sch': schematic(
            'ground_receiver','USB ground receiver',receiver()),
        BASE/'connectivity.csv': manifest.getvalue(),
        BASE.parent/'docs/schematics/vehicle.svg': svg_schematic(PARTS,'Vehicle telemetry schematic connectivity'),
        BASE.parent/'docs/schematics/receiver.svg': svg_schematic(receiver(),'Pit receiver schematic connectivity'),
        BASE.parent/'docs/schematics/board.svg': svg_board(),
    }


def check():
    import re

    firmware=(BASE.parent/'firmware/shared/pins.h').read_text()
    for signal,gpio in PINS.items():
        assert re.search(rf'\b{signal}\s*=\s*{gpio}\b',firmware), (signal,gpio)
        assert PARTS['U3'][1][MODULE[gpio]]==(f'IO{gpio}',signal)
    for i,net in enumerate(RADIO,1):
        assert PARTS['J9'][1][i][1]==receiver()['J2'][1][i][1]==net
    assert [net for _,net in PARTS['J4'][1].values()]==['5V','GND','VOUT_LEM','VREF_LEM','OCD_LEM']
    assert [net for _,net in PARTS['J6'][1].values()]==['3V3','GND','ONE_WIRE']
    assert [net for _,net in PARTS['J7'][1].values()]==['3V3','GND','SDA','SCL','GND','IMU1_INT']
    assert [net for _,net in PARTS['J8'][1].values()]==['3V3','GND','SDA','SCL','3V3','IMU2_INT']
    for target,expected in outputs().items():
        if target.read_text()!=expected:
            raise SystemExit(f'Regenerate stale CAD artifact with python hardware/build_cad.py: {target.relative_to(BASE.parent)}')
    readme=BASE.parent/'README.md'
    if readme.exists() and '<!-- PINMAP:BEGIN -->' in readme.read_text():
        expected=wiring().split('| Signal |',1)[1].split('\n\n',1)[0]
        actual=readme.read_text().split('<!-- PINMAP:BEGIN -->\n',1)[1].split('\n<!-- PINMAP:END -->',1)[0]
        assert actual=='| Signal |'+expected,'README pin table is out of sync'
    print('Canonical GPIOs, firmware assignments, carrier nets and generated CAD agree.')


if __name__=='__main__':
    if sys.argv[1:]==['--check']:
        check()
    elif not sys.argv[1:]:
        for target,contents in outputs().items():
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_text(contents)
    else:
        raise SystemExit('usage: python hardware/build_cad.py [--check]')
