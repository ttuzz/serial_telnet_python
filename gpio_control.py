"""
GPIO Control Module for Raspberry Pi 5
Controls Boot and Reset GPIO pins
Works on Raspberry Pi, falls back to simulation on other platforms
"""

import json
import os
from typing import Callable, Optional

# Try to import GPIO library (works on Raspberry Pi)
GPIO_AVAILABLE = False
try:
    import gpiod
    from gpiod.line import Direction, Value
    GPIO_AVAILABLE = True
    GPIO_LIB = "gpiod"
except ImportError:
    try:
        import RPi.GPIO as GPIO
        GPIO_AVAILABLE = True
        GPIO_LIB = "RPi.GPIO"
    except ImportError:
        GPIO_LIB = "simulation"


class GPIOController:
    """
    GPIO Controller for Boot and Reset pins
    Supports gpiod (recommended for Pi5) and RPi.GPIO (legacy)
    Falls back to simulation mode when not on Raspberry Pi
    """
    
    DEFAULT_CONFIG = {
        "boot_gpio": 17,      # Default GPIO pin for Boot
        "reset_gpio": 27,     # Default GPIO pin for Reset
        "boot_active_high": True,   # True = HIGH when checked
        "reset_active_high": True,  # True = HIGH when checked
        "chip": "/dev/gpiochip4"    # For Pi5, use gpiochip4
    }
    
    def __init__(self, config_file: str = "gpio_config.json"):
        self.config_file = config_file
        self.config = self.DEFAULT_CONFIG.copy()
        self.load_config()
        
        # State tracking
        self.boot_state = False
        self.reset_state = False
        
        # gpiod specific
        self.chip = None
        self.boot_line = None
        self.reset_line = None
        self.request = None
        
        # Callbacks for state changes
        self.on_state_change: Optional[Callable] = None
        
        # Initialize GPIO
        self._init_gpio()
        
    def _init_gpio(self):
        """Initialize GPIO based on available library"""
        if not GPIO_AVAILABLE:
            print("[GPIO] Simülasyon modu - GPIO kütüphanesi bulunamadı")
            return
            
        try:
            if GPIO_LIB == "gpiod":
                self._init_gpiod()
            elif GPIO_LIB == "RPi.GPIO":
                self._init_rpigpio()
        except Exception as e:
            print(f"[GPIO] Başlatma hatası: {e}")
            print("[GPIO] Simülasyon moduna geçiliyor")
            
    def _init_gpiod(self):
        """Initialize using gpiod (recommended for Pi5)"""
        try:
            self.chip = gpiod.Chip(self.config["chip"])
            
            # Request lines for output
            self.request = gpiod.request_lines(
                self.config["chip"],
                consumer="serial_telnet_gpio",
                config={
                    self.config["boot_gpio"]: gpiod.LineSettings(
                        direction=Direction.OUTPUT,
                        output_value=Value.INACTIVE
                    ),
                    self.config["reset_gpio"]: gpiod.LineSettings(
                        direction=Direction.OUTPUT,
                        output_value=Value.INACTIVE
                    )
                }
            )
            print(f"[GPIO] gpiod başlatıldı - Boot: GPIO{self.config['boot_gpio']}, Reset: GPIO{self.config['reset_gpio']}")
        except Exception as e:
            print(f"[GPIO] gpiod hatası: {e}")
            raise
            
    def _init_rpigpio(self):
        """Initialize using RPi.GPIO (legacy)"""
        try:
            GPIO.setmode(GPIO.BCM)
            GPIO.setwarnings(False)
            GPIO.setup(self.config["boot_gpio"], GPIO.OUT, initial=GPIO.LOW)
            GPIO.setup(self.config["reset_gpio"], GPIO.OUT, initial=GPIO.LOW)
            print(f"[GPIO] RPi.GPIO başlatıldı - Boot: GPIO{self.config['boot_gpio']}, Reset: GPIO{self.config['reset_gpio']}")
        except Exception as e:
            print(f"[GPIO] RPi.GPIO hatası: {e}")
            raise
            
    def set_boot(self, state: bool):
        """Set Boot GPIO state"""
        self.boot_state = state
        actual_state = state if self.config["boot_active_high"] else not state
        self._set_gpio(self.config["boot_gpio"], actual_state)
        
        if self.on_state_change:
            self.on_state_change("boot", state)
            
    def set_reset(self, state: bool):
        """Set Reset GPIO state"""
        self.reset_state = state
        actual_state = state if self.config["reset_active_high"] else not state
        self._set_gpio(self.config["reset_gpio"], actual_state)
        
        if self.on_state_change:
            self.on_state_change("reset", state)
            
    def _set_gpio(self, pin: int, state: bool):
        """Set GPIO pin state"""
        if not GPIO_AVAILABLE:
            print(f"[GPIO SIM] Pin {pin} -> {'HIGH' if state else 'LOW'}")
            return
            
        try:
            if GPIO_LIB == "gpiod" and self.request:
                self.request.set_value(pin, Value.ACTIVE if state else Value.INACTIVE)
            elif GPIO_LIB == "RPi.GPIO":
                GPIO.output(pin, GPIO.HIGH if state else GPIO.LOW)
        except Exception as e:
            print(f"[GPIO] Pin {pin} ayarlama hatası: {e}")
            
    def get_boot_state(self) -> bool:
        """Get current Boot state"""
        return self.boot_state
        
    def get_reset_state(self) -> bool:
        """Get current Reset state"""
        return self.reset_state
        
    def pulse_reset(self, duration_ms: int = 100):
        """Pulse reset pin (HIGH then LOW)"""
        import threading
        
        def do_pulse():
            import time
            self.set_reset(True)
            time.sleep(duration_ms / 1000.0)
            self.set_reset(False)
            
        thread = threading.Thread(target=do_pulse, daemon=True)
        thread.start()
        
    def pulse_boot(self, duration_ms: int = 100):
        """Pulse boot pin (HIGH then LOW)"""
        import threading
        
        def do_pulse():
            import time
            self.set_boot(True)
            time.sleep(duration_ms / 1000.0)
            self.set_boot(False)
            
        thread = threading.Thread(target=do_pulse, daemon=True)
        thread.start()
        
    def load_config(self):
        """Load GPIO configuration from JSON file"""
        try:
            config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), self.config_file)
            if os.path.exists(config_path):
                with open(config_path, 'r', encoding='utf-8') as f:
                    loaded = json.load(f)
                    gpio_config = loaded.get('gpio', {})
                    self.config.update(gpio_config)
                    print(f"[GPIO] Config yüklendi: {self.config}")
        except Exception as e:
            print(f"[GPIO] Config yükleme hatası: {e}")
            
    def save_config(self):
        """Save GPIO configuration to JSON file"""
        try:
            config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), self.config_file)
            
            # Load existing config or create new
            existing = {}
            if os.path.exists(config_path):
                with open(config_path, 'r', encoding='utf-8') as f:
                    existing = json.load(f)
                    
            existing['gpio'] = self.config
            
            with open(config_path, 'w', encoding='utf-8') as f:
                json.dump(existing, f, indent=2, ensure_ascii=False)
                
        except Exception as e:
            print(f"[GPIO] Config kaydetme hatası: {e}")
            
    def update_config(self, boot_gpio: int = None, reset_gpio: int = None,
                      boot_active_high: bool = None, reset_active_high: bool = None,
                      chip: str = None):
        """Update GPIO configuration"""
        if boot_gpio is not None:
            self.config["boot_gpio"] = boot_gpio
        if reset_gpio is not None:
            self.config["reset_gpio"] = reset_gpio
        if boot_active_high is not None:
            self.config["boot_active_high"] = boot_active_high
        if reset_active_high is not None:
            self.config["reset_active_high"] = reset_active_high
        if chip is not None:
            self.config["chip"] = chip
            
        self.save_config()
        
    def cleanup(self):
        """Cleanup GPIO resources"""
        try:
            # Set pins to LOW before cleanup
            self.set_boot(False)
            self.set_reset(False)
            
            if GPIO_LIB == "gpiod" and self.request:
                self.request.release()
                self.request = None
            elif GPIO_LIB == "RPi.GPIO":
                GPIO.cleanup([self.config["boot_gpio"], self.config["reset_gpio"]])
                
            print("[GPIO] Cleanup tamamlandı")
        except Exception as e:
            print(f"[GPIO] Cleanup hatası: {e}")
            
    def get_info(self) -> dict:
        """Get GPIO information"""
        return {
            "library": GPIO_LIB,
            "available": GPIO_AVAILABLE,
            "boot_gpio": self.config["boot_gpio"],
            "reset_gpio": self.config["reset_gpio"],
            "boot_state": self.boot_state,
            "reset_state": self.reset_state,
            "boot_active_high": self.config["boot_active_high"],
            "reset_active_high": self.config["reset_active_high"]
        }


# Singleton instance for easy access
_gpio_controller: Optional[GPIOController] = None

def get_gpio_controller(config_file: str = "gpio_config.json") -> GPIOController:
    """Get or create GPIO controller singleton"""
    global _gpio_controller
    if _gpio_controller is None:
        _gpio_controller = GPIOController(config_file)
    return _gpio_controller


if __name__ == "__main__":
    # Test module
    print("GPIO Control Module Test")
    print(f"GPIO Library: {GPIO_LIB}")
    print(f"GPIO Available: {GPIO_AVAILABLE}")
    
    controller = get_gpio_controller()
    info = controller.get_info()
    print(f"Info: {info}")
    
    print("\nTesting Boot pin...")
    controller.set_boot(True)
    print(f"Boot state: {controller.get_boot_state()}")
    controller.set_boot(False)
    
    print("\nTesting Reset pin...")
    controller.set_reset(True)
    print(f"Reset state: {controller.get_reset_state()}")
    controller.set_reset(False)
    
    controller.cleanup()
