#pragma once
#include <cstdint>

namespace forza::telemetry {
// Raw, post-overlay player-one inputs. These are not remapped game actions.
void Input(bool connected, uint8_t left, uint8_t right, uint16_t buttons, int16_t steer);
// The game's rumble request for player one (XamInputSetState); tells driving from a menu.
void Rumble(uint16_t left, uint16_t right);
void Physics(uint8_t* base);
// The player's car in the world (x east, z as the track files store it), when one is loaded.
bool LocalCarPosition(uint8_t* base, float& x, float& z);
// The player's car position and forward vector (world, y up).
bool LocalCarPose(uint8_t* base, float position[3], float forward[3]);
// The player's car's controls, wheels and gear (platform/car_physics.h), when it is loaded.
struct CarPhysicsView {
  float rpm, redline, speed, controls[5], slip[4], slip_angle[4], wheel_speed[4], suspension[4];
  bool contact[4];
  uint8_t gear;
};
bool LocalCarPhysics(uint8_t* base, CarPhysicsView& out);
// Only its gear and rpm, cheap enough for every rumble request (#997): each read checks the page's
// protection, which parses /proc/self/maps on Linux before 6.11. `car` is the caller's: the car
// found last and when, looked up again every 500 ms or when it is gone.
struct CarRef {
  uint32_t car = 0;
  uint64_t time = 0;
};
bool LocalCarGear(uint8_t* base, CarRef& car, uint8_t& gear, float& rpm);
}
