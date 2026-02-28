// Monitor data from a solar battery charge controller via a RS485 inerface
// for OOYCYOO MPPT 100A Solar Charge Controller 24V 

// works with "ESP32 Dev Module"

// Data format  is  e.g.
// 85 1 16 0 214 0 252 0    24  0 0  2 17  0 13  1 2  0 250  0 0  0 0  0 0  1 144  0 0 0 0 169
// Config...............    Dta      Upv   Ibat  Ubat  Temp                  kWh ?        Ptot

// or (guess from LCD to charger)
// 85 1 20 0 214 0 252 0    24 0 0 0 0 0 0 0    0 0 0 0 0 0 0 0    0 0 0 0 0 0 0 255    

// #include <ESP8266WiFi.h>
// #include <ESP8266HTTPClient.h>
#include <Arduino.h>

#include <WiFi.h>
#include <WiFiMulti.h>

#include <HTTPClient.h>

#define CHRG_NO 1

#define PK_NO 0
#define PK_CFG 1
#define PK_DTA 2


#define SERVER_IP "<SERVER_IP>"

#ifndef STASSID
#define STASSID "<WLAN_ID>"
#define STAPSK  "<WLAN_KEY>"
#define API_KEY "<UPLOAD_API_KEY>"
#endif


#define MEASURE_U_PV   0
#define MEASURE_U_BAT  1
#define MEASURE_I_BAT  2
#define MEASURE_TEMP   3
#define MEASURE_KW_TOT 4
#define MEASURE_BATPCT 5

// Variables

byte valB[26];
byte avgCnt = 0;
byte valCnt = 0;

byte sampeAvg = 100;

unsigned long aggUpv  = 0;
unsigned long aggUbat = 0;
unsigned long aggIbat = 0;
unsigned long aggTemp = 0;
unsigned long aggKW   = 0;

unsigned long t1, t2, bitLen;

int bitCnt = 0;

byte packet = PK_NO;

// ----------------------------------------------------------------------------
WiFiMulti wifiMulti;

void setup() {
	Serial.begin(9600);
  
  while (!Serial);
  Serial.println();
  Serial.println("Start Receiver ...");
  
  wifiMulti.addAP( STASSID, STAPSK );


  Serial2.begin(9600);
  for ( byte i = 0; i < 24; i++ ) {
    valB[i] = 0;
  }
}

// ----------------------------------------------------------------------------

boolean valNotEmpty() {
  for ( byte i = 3; i < 12; i++ ) {
    if ( valB[i] != 0 ) { return true; }
  }
  return false;
}

// ----------------------------------------------------------------------------

void aggregateData() {
  // for ( byte i = 0; i < 24; i++ ) {
  //   Serial.print( valB[i] );
  //   Serial.print( " " );
  // }
  // check for plausible data
  if ( valB[0] != 0 || valB[1] != 24 || valB[2] != 0 || valB[3] != 0 ) { Serial.println( " XXXXX" ); return; }
  //Serial.println( );
  unsigned long calcRaw; 
  // 0  24 0 0  2 31  0 18  1 2  1 14  0 0  0 0  0 0  1 144  0 0  0 101 
  calcRaw =  valB[ 4] << 8;
  aggUpv  += calcRaw;
  aggUpv  += valB[ 5];
  // Serial.print( "aggUpv " ); Serial.print( aggUpv); Serial.print( " " );

  calcRaw =  valB[ 6] << 8;
  aggIbat += calcRaw;
  aggIbat += valB[ 7];
  // Serial.print( "aggUbat " ); Serial.print( aggUbat); Serial.print( " " );
  
  calcRaw =  valB[ 8] << 8;
  aggUbat += calcRaw;
  aggUbat += valB[ 9];
  // Serial.print( "aggIbat " ); Serial.print( aggIbat); Serial.print( " " );
  
  calcRaw =  valB[10] << 8;
  aggTemp += calcRaw;
  aggTemp += valB[11];
  // Serial.print( "aggTemp " ); Serial.print( aggTemp); Serial.print( " " );

  calcRaw =  valB[18] << 8;
  aggKW   += calcRaw;
  aggKW   += valB[19];
  // Serial.print( "aggKW " ); Serial.print( aggKW); 
   Serial.print( "." );
}

// ----------------------------------------------------------------------------

double oneVal = 0;
  
void sendOutData() {
  Serial.println( );
  String result = "";
  oneVal = aggUpv;
  oneVal /= 10;
  oneVal /= sampeAvg;
  result += String( "U(PV) " + String(oneVal) +" V  " ); 
  sendDta( CHRG_NO, MEASURE_U_PV, oneVal );
  
  oneVal = aggIbat;
  oneVal /= 10;
  oneVal /= sampeAvg;
  result += String( "I(bat) " + String(oneVal) +" A  " ); 
  sendDta( CHRG_NO, MEASURE_I_BAT, oneVal );
  
  oneVal = aggUbat;
  oneVal /= 10;
  oneVal /= sampeAvg;
  result += String( "U(Bat) " + String(oneVal) +" V  " ); 
  sendDta( CHRG_NO, MEASURE_U_BAT, oneVal );

  double batPct = 0;
  if ( oneVal > 27.2 ) { batPct = 100.0; } else 
  if ( oneVal > 26.8 ) { batPct =  90.0; } else 
  if ( oneVal > 26.6 ) { batPct =  80.0; } else 
  if ( oneVal > 26.4 ) { batPct =  70.0; } else 
  if ( oneVal > 26.1 ) { batPct =  60.0; } else 
  if ( oneVal > 26.0 ) { batPct =  40.0; } else 
  if ( oneVal > 25.8 ) { batPct =  30.0; } else 
  if ( oneVal > 25.6 ) { batPct =  20.0; } else 
  if ( oneVal > 24.0 ) { batPct =  10.0; } else { batPct = 0.0; } 
  sendDta( CHRG_NO, MEASURE_BATPCT, batPct );

  oneVal = aggTemp;
  oneVal /= 10;
  oneVal /= sampeAvg;
  result += String( "T " + String(oneVal) +" C  " ); 
  sendDta( CHRG_NO, MEASURE_TEMP, oneVal );

  oneVal = aggKW;
  oneVal /= 10;
  oneVal /= sampeAvg;
  result += String( "P " + String(oneVal) +" kWh " ); 
  sendDta( CHRG_NO, MEASURE_KW_TOT, oneVal );

  Serial.println( result );
  
  for ( byte i = 0; i < 24; i++ ) {
    valB[i] = 0;
  }
  aggUpv  = 0;
  aggUbat = 0;
  aggIbat = 0;
  aggTemp = 0;
  aggKW   = 0;
}

void sendDta( byte chrgNo, byte key, double value ) {
  char buf[50];
  if(( wifiMulti.run() == WL_CONNECTED)) { // wait for WiFi connection

    char floatStr[10];
    buf[0] = 0;
    dtostrf( value, 4, 2, floatStr );

    switch ( key ) {
      
      case MEASURE_U_PV:
        sprintf( buf, "{\"src\":\"Chrg%d\",\"fld\":\"UPV\",\"val\":%s}", chrgNo, floatStr );
        break;
      
      case MEASURE_U_BAT:
        sprintf( buf, "{\"src\":\"Chrg%d\",\"fld\":\"UBAT\",\"val\":%s}", chrgNo, floatStr );
        break;
      
      case MEASURE_I_BAT:
        sprintf( buf, "{\"src\":\"Chrg%d\",\"fld\":\"IBAT\",\"val\":%s}", chrgNo, floatStr );
        break;
      
      case MEASURE_TEMP:
        sprintf( buf, "{\"src\":\"Chrg%d\",\"fld\":\"TEMP\",\"val\":%s}", chrgNo, floatStr );
        break;
      
      case MEASURE_KW_TOT:
        sprintf( buf, "{\"src\":\"Chrg%d\",\"fld\":\"KWTOT\",\"val\":%s}", chrgNo, floatStr );
        break;
      
      case MEASURE_BATPCT:
        sprintf( buf, "{\"src\":\"Chrg%d\",\"fld\":\"BATPCT\",\"val\":%s}", chrgNo, floatStr );
        break;

      default:
        Serial.println( "sendDta: key invalid") ;
        return;
        break;
    }
     
    Serial.print(buf);

    HTTPClient http;
    
    // configure API server and URL
    http.begin( "http://" SERVER_IP "/pv/tst?key=" API_KEY ); 
    http.addHeader( "Content-Type", "application/json") ;

    Serial.print("[HTTP] POST: ");
    int httpCode = 0;

    httpCode = http.POST( buf );
  
    // httpCode will be negative on error
    if (httpCode > 0) {
      Serial.printf(" ... code: %d\n", httpCode);
      if (httpCode != HTTP_CODE_OK) {
        const String& payload = http.getString();
        Serial.println("[HTTP] ERROR:\n"); Serial.println(payload);
      }
    } else {
      Serial.printf("... failed, error: %s\n", http.errorToString(httpCode).c_str());
    }
  
    http.end();
  } else {
     Serial.println("WIFI not connected");
  }
}
// ----------------------------------------------------------------------------

void loop() {


  if ( Serial2.available() ) {

    byte b = Serial2.read();
    t1 = millis();

    // if ( b == 85 ) {
    //   Serial.println( " " );
    // }
    // Serial.print( b ); 
    // Serial.print( " " );

    if ( bitCnt == 1 ) {
      if ( b == 85 ) { packet = PK_CFG; } else 
      if ( b == 24 ) { packet = PK_DTA; } else  { bitCnt = 0; }
    } 

    if (  packet == PK_CFG  ) {
      // Serial.print( b ); 
      // Serial.print( "_" ); 
      if ( bitCnt == 7 ) { bitCnt = 0; }
    }
    if (  packet == PK_DTA  ) {
      valB[ bitCnt ] = b;
     
      if ( bitCnt == 23 ) {
        packet = PK_NO;
        if ( valNotEmpty() ) {
          valCnt++;
          aggregateData();
          if ( valCnt == sampeAvg ) {
            sendOutData();
            valCnt = 0;
          }
        }
        bitCnt = 0;

      }
    }

    bitCnt ++;
  }

}

// PV 0.1 A 48 V Bat 0.4 A 25,7 V 25 C
//    0   474     4   257   250     0     0     0   400     0     0 
//        Upv    Ibat Ubat  Temp

// 1st 
// Config
// ID?  PVoff      LoadOn
//            LoadOff
// 85 1 20 0 214 0 252 0    24 0 0 0 0 0 0 0    0 0 0 0 0 0 0 0    0 0 0 0 0 0 0 255    

// 2nd 
//           Config...............    
//           _85 __1 _20 __0 214 __0 252 __0    
// ID        ???            
// PV off            ^^^ 
// Load off                  ^^^
// Load on                           ^^^
//                      

//       Data.........................................................
//       Cnt.    PVu  PVi        Temp                 ???         Psum
//       24 0 0 1 162 0 8 1    5 0 250 0 0 0 0 0    0 1 144 0 0 0 0 59    

// PV 0.2 A / 41 V    Bat 0.5 A / 27.1V / 75 %     Temp 25 C   Load 26.1 V  0 A
// 85 1 20 0 214 0 252 0    24 0 0 1 162 0 8 1    5 0 250 0 0 0 0 0    0 1 144 0 0 0 0 59    

// PV 0.6 A / 51 V    Bat  1,4 A / 25,9 V  / 77 %   Temp 25 C    Load 25,9 V / 0 A
// 85 1 16 0 214 0 252 0    24 0 0 2 17 0 13 1    2 0 250 0 0 0 0 0    0 1 144 0 0 0 0 169

// 85 1 20 0 214 0 252 0    24 0 0 1 162 0 8 1    5 0 250 0 0 0 0 0    0 1 144 0 0 0 0 59    
// 85 1 20 0 214 0 252 0    24 0 0 1 168 0 8 1    5 0 250 0 0 0 0 0    0 1 144 0 0 0 0 65    
// 85 1 20 0 214 0 252 0    24 0 0 1 168 0 8 1    5 0 250 0 0 0 0 0    0 1 144 0 0 0 0 65    
// 85 1 20 0 214 0 252 0    24 0 0 1 168 0 8 1    5 0 250 0 0 0 0 0    0 1 144 0 0 0 0 65    
// 85 1 20 0 214 0 252 0    24 0 0 1 170 0 8 1    5 0 250 0 0 0 0 0    0 1 144 0 0 0 0 67    
// 85 1 20 0 214 0 252 0    24 0 0 1 171 0 8 1    5 0 250 0 0 0 0 0    0 1 144 0 0 0 0 68    