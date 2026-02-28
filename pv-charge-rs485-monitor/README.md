# pv-charge-rs485-monitor

Monitor data from a solar battery charge controller via a RS485 inerface


# Data analytics

Data is send in 9600 baud.

Data format  is  e.g.

    85 1 16 0 214 0 252 0    24 0 0 2 17 0 13 1    2 0 250 0 0 0 0 0    0 1 144 0 0 0 0 169
or (guess from LCD to charger)

    85 1 20 0 214 0 252 0    24 0 0 0 0 0 0 0    0 0 0 0 0 0 0 0    0 0 0 0 0 0 0 255    

## What I found out
* 1st 8 byte are the config, always indicated by the leading 85
* 2nd 24 bytes are the charge controller data  always indicated by the leading 24
* it seems that values are 2 bytes, most sigificant is 1st, e.g. `... 2 17 ...` means: `2 << 8 + 17 = 527` 

# Two byte decoding of data

    07.08. 20:00
       0    70     0   258   250     1     0     0   400   256     0 




    // PV  7.9A /  V    Bat   A /  V  /  %   Temp  C    Load   /  A
    // 85;1;20;0;214;0;252;0;___   24;0;0;2;126;0;61;1;___3;0;250;0;0;0;0;0;___0;1;144;0;0;0;0;75;___
    // 15.1 A  Bat 29 A
    // 5;1;20;0;214;0;252;0;___    24;0;0;1;255;1;27;1;___9;0;250;0;0;0;0;0;___0;1;144;0;0;0;0;176;___
    //                                  PV A^ ^^  
    // PV  9.3 A / 60 V    Bat   20.9 A / 25.8  V  /  %   Temp  25 C    Load  26 V /  A
    // 85;1;20;0;214;0;252;0;___;  24;0;0;2;110;0;92;1;___;3;0;250;0;0;0;0;0;___;0;1;144;0;0;0;0;90;___;

    // PV  3.4 A /  56 V    Bat 7  A / 26  V  /  %   Temp  C    Load   /  A
    // 85;1;20;0;214;0;252;0;___;  24;0;0;2;21;0;68;1;___;4;0;250;0;0;0;0;0;___;0;1;144;0;0;0;0;234;___;

## Config bytes

                Config...............    
                _85 __1 _20 __0 214 __0 252 __0    
    ID          ???            
    PV off              ^^^ 
    Load off                    ^^^
    Load on                             ^^^