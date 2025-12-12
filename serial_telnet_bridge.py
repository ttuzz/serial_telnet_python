"""
Serial to Telnet Bridge Application
PyQt6 based application for bridging serial port to telnet server
"""

import sys
import json
import os
from datetime import datetime
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGroupBox, QLabel, QLineEdit, QComboBox, QPushButton, QTextEdit,
    QCheckBox, QSpinBox, QSplitter, QStatusBar, QMessageBox, QFrame
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer, QSettings
from PyQt6.QtGui import QFont, QTextCursor, QColor
import serial
import serial.tools.list_ports
import socket
try:
    import telnetlib
    TELNET_IMPL = telnetlib
except Exception:
    class _TelnetFallback:
        """Minimal telnet-like fallback using plain TCP socket."""
        def __init__(self, host, port, timeout=10):
            self.sock = socket.create_connection((host, port), timeout)
            # non-blocking-ish reads via short timeout
            self.sock.settimeout(0.1)

        def read_some(self):
            try:
                data = self.sock.recv(4096)
                return data if data else b""
            except (socket.timeout, BlockingIOError):
                return b""
            except Exception:
                return b""

        def write(self, data):
            try:
                # ensure bytes
                if isinstance(data, str):
                    data = data.encode('utf-8', errors='replace')
                self.sock.sendall(data)
            except Exception:
                pass

        def close(self):
            try:
                self.sock.close()
            except Exception:
                pass

    TELNET_IMPL = _TelnetFallback
import threading


CONFIG_FILE = "serial_telnet_config.json"


class TelnetWorker(QThread):
    """Worker thread for telnet connection"""
    data_received = pyqtSignal(bytes)
    connection_status = pyqtSignal(bool, str)
    
    def __init__(self):
        super().__init__()
        self.telnet = None
        self.running = False
        self.host = ""
        self.port = 23
        
    def connect_to_server(self, host, port):
        self.host = host
        self.port = port
        self.running = True
        self.start()
        
    def run(self):
        try:
            # Use TELNET_IMPL which is either stdlib telnetlib or socket-based fallback
            self.telnet = TELNET_IMPL(self.host, self.port, timeout=10)
            self.connection_status.emit(True, f"Telnet bağlandı: {self.host}:{self.port}")
            
            while self.running:
                try:
                    data = self.telnet.read_some()
                    if data:
                        self.data_received.emit(data)
                except EOFError:
                    self.connection_status.emit(False, "Telnet bağlantısı kapandı")
                    break
                except Exception as e:
                    if self.running:
                        self.connection_status.emit(False, f"Telnet okuma hatası: {str(e)}")
                    break
        except Exception as e:
            self.connection_status.emit(False, f"Telnet bağlantı hatası: {str(e)}")
            
    def send_data(self, data):
        if self.telnet:
            try:
                self.telnet.write(data)
                return True
            except Exception as e:
                self.connection_status.emit(False, f"Telnet gönderme hatası: {str(e)}")
                return False
        return False
        
    def disconnect(self):
        self.running = False
        if self.telnet:
            try:
                self.telnet.close()
            except:
                pass
            self.telnet = None


class SerialWorker(QThread):
    """Worker thread for serial connection"""
    data_received = pyqtSignal(bytes)
    connection_status = pyqtSignal(bool, str)
    
    def __init__(self):
        super().__init__()
        self.serial_port = None
        self.running = False
        
    def connect_to_port(self, port, baudrate, bytesize, parity, stopbits):
        try:
            self.serial_port = serial.Serial(
                port=port,
                baudrate=baudrate,
                bytesize=bytesize,
                parity=parity,
                stopbits=stopbits,
                timeout=0.1
            )
            self.running = True
            self.connection_status.emit(True, f"Serial bağlandı: {port} @ {baudrate}")
            self.start()
            return True
        except Exception as e:
            self.connection_status.emit(False, f"Serial bağlantı hatası: {str(e)}")
            return False
            
    def run(self):
        while self.running:
            try:
                if self.serial_port and self.serial_port.in_waiting > 0:
                    data = self.serial_port.read(self.serial_port.in_waiting)
                    if data:
                        self.data_received.emit(data)
            except Exception as e:
                if self.running:
                    self.connection_status.emit(False, f"Serial okuma hatası: {str(e)}")
                break
            self.msleep(10)
            
    def send_data(self, data):
        if self.serial_port and self.serial_port.is_open:
            try:
                self.serial_port.write(data)
                return True
            except Exception as e:
                self.connection_status.emit(False, f"Serial gönderme hatası: {str(e)}")
                return False
        return False
        
    def disconnect(self):
        self.running = False
        if self.serial_port:
            try:
                self.serial_port.close()
            except:
                pass
            self.serial_port = None


class DataTerminal(QGroupBox):
    """Custom terminal widget for displaying data"""
    
    def __init__(self, title, parent=None):
        super().__init__(title, parent)
        self.setup_ui()
        
    def setup_ui(self):
        layout = QVBoxLayout()
        
        # Control buttons
        btn_layout = QHBoxLayout()
        
        self.hex_checkbox = QCheckBox("HEX Gösterimi")
        self.hex_checkbox.stateChanged.connect(self.refresh_display)
        btn_layout.addWidget(self.hex_checkbox)
        
        self.timestamp_checkbox = QCheckBox("Zaman Damgası")
        self.timestamp_checkbox.setChecked(True)
        btn_layout.addWidget(self.timestamp_checkbox)
        
        btn_layout.addStretch()
        
        self.clear_btn = QPushButton("Temizle")
        self.clear_btn.clicked.connect(self.clear_terminal)
        btn_layout.addWidget(self.clear_btn)
        
        layout.addLayout(btn_layout)
        
        # Text display
        self.text_display = QTextEdit()
        self.text_display.setReadOnly(True)
        self.text_display.setFont(QFont("Consolas", 10))
        self.text_display.setStyleSheet("""
            QTextEdit {
                background-color: #1e1e1e;
                color: #00ff00;
                border: 1px solid #333;
            }
        """)
        layout.addWidget(self.text_display)
        
        self.setLayout(layout)
        
        # Data storage for hex toggle
        self.raw_data_log = []
        
    def append_data(self, data: bytes, is_hex=None):
        """Append data to terminal"""
        if is_hex is None:
            is_hex = self.hex_checkbox.isChecked()
            
        timestamp = ""
        if self.timestamp_checkbox.isChecked():
            timestamp = f"[{datetime.now().strftime('%H:%M:%S.%f')[:-3]}] "
            
        # Store raw data
        self.raw_data_log.append((timestamp, data))
        
        # Format display
        if is_hex:
            display_text = ' '.join(f'{b:02X}' for b in data)
        else:
            try:
                display_text = data.decode('utf-8', errors='replace')
            except:
                display_text = data.decode('latin-1', errors='replace')
                
        self.text_display.moveCursor(QTextCursor.MoveOperation.End)
        self.text_display.insertPlainText(f"{timestamp}{display_text}\n")
        self.text_display.moveCursor(QTextCursor.MoveOperation.End)
        
    def refresh_display(self):
        """Refresh display when hex mode changes"""
        self.text_display.clear()
        is_hex = self.hex_checkbox.isChecked()
        
        for timestamp, data in self.raw_data_log:
            if is_hex:
                display_text = ' '.join(f'{b:02X}' for b in data)
            else:
                try:
                    display_text = data.decode('utf-8', errors='replace')
                except:
                    display_text = data.decode('latin-1', errors='replace')
            self.text_display.insertPlainText(f"{timestamp}{display_text}\n")
        self.text_display.moveCursor(QTextCursor.MoveOperation.End)
        
    def clear_terminal(self):
        """Clear terminal content"""
        self.text_display.clear()
        self.raw_data_log.clear()


class MainWindow(QMainWindow):
    """Main application window"""
    
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Serial ↔ Telnet Bridge")
        self.setMinimumSize(900, 700)
        
        # Workers
        self.serial_worker = SerialWorker()
        self.telnet_worker = TelnetWorker()
        
        # Connection state
        self.serial_connected = False
        self.telnet_connected = False
        
        self.setup_ui()
        self.setup_connections()
        self.load_config()
        self.refresh_serial_ports()
        
    def setup_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        
        # Configuration section
        config_layout = QHBoxLayout()
        
        # Serial Configuration
        serial_group = QGroupBox("Serial Port Ayarları")
        serial_layout = QVBoxLayout()
        
        # Port selection
        port_layout = QHBoxLayout()
        port_layout.addWidget(QLabel("Port:"))
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(150)
        port_layout.addWidget(self.port_combo)
        self.refresh_ports_btn = QPushButton("🔄")
        self.refresh_ports_btn.setMaximumWidth(30)
        self.refresh_ports_btn.clicked.connect(self.refresh_serial_ports)
        port_layout.addWidget(self.refresh_ports_btn)
        serial_layout.addLayout(port_layout)
        
        # Baudrate
        baud_layout = QHBoxLayout()
        baud_layout.addWidget(QLabel("Baudrate:"))
        self.baudrate_combo = QComboBox()
        self.baudrate_combo.addItems(['9600', '19200', '38400', '57600', '115200', '230400', '460800', '921600'])
        self.baudrate_combo.setCurrentText('115200')
        baud_layout.addWidget(self.baudrate_combo)
        serial_layout.addLayout(baud_layout)
        
        # Data bits
        data_layout = QHBoxLayout()
        data_layout.addWidget(QLabel("Data Bits:"))
        self.databits_combo = QComboBox()
        self.databits_combo.addItems(['5', '6', '7', '8'])
        self.databits_combo.setCurrentText('8')
        data_layout.addWidget(self.databits_combo)
        serial_layout.addLayout(data_layout)
        
        # Parity
        parity_layout = QHBoxLayout()
        parity_layout.addWidget(QLabel("Parity:"))
        self.parity_combo = QComboBox()
        self.parity_combo.addItems(['None', 'Even', 'Odd', 'Mark', 'Space'])
        parity_layout.addWidget(self.parity_combo)
        serial_layout.addLayout(parity_layout)
        
        # Stop bits
        stop_layout = QHBoxLayout()
        stop_layout.addWidget(QLabel("Stop Bits:"))
        self.stopbits_combo = QComboBox()
        self.stopbits_combo.addItems(['1', '1.5', '2'])
        stop_layout.addWidget(self.stopbits_combo)
        serial_layout.addLayout(stop_layout)
        
        # Serial connect button
        self.serial_connect_btn = QPushButton("Serial Bağlan")
        self.serial_connect_btn.setStyleSheet("background-color: #4CAF50; color: white;")
        self.serial_connect_btn.clicked.connect(self.toggle_serial_connection)
        serial_layout.addWidget(self.serial_connect_btn)
        
        serial_group.setLayout(serial_layout)
        config_layout.addWidget(serial_group)
        
        # Telnet Configuration
        telnet_group = QGroupBox("Telnet Sunucu Ayarları")
        telnet_layout = QVBoxLayout()
        
        # Host
        host_layout = QHBoxLayout()
        host_layout.addWidget(QLabel("Host:"))
        self.host_input = QLineEdit()
        self.host_input.setPlaceholderText("192.168.1.1")
        host_layout.addWidget(self.host_input)
        telnet_layout.addLayout(host_layout)
        
        # Port
        tport_layout = QHBoxLayout()
        tport_layout.addWidget(QLabel("Port:"))
        self.telnet_port_spin = QSpinBox()
        self.telnet_port_spin.setRange(1, 65535)
        self.telnet_port_spin.setValue(23)
        tport_layout.addWidget(self.telnet_port_spin)
        telnet_layout.addLayout(tport_layout)
        
        telnet_layout.addStretch()
        
        # Telnet connect button
        self.telnet_connect_btn = QPushButton("Telnet Bağlan")
        self.telnet_connect_btn.setStyleSheet("background-color: #2196F3; color: white;")
        self.telnet_connect_btn.clicked.connect(self.toggle_telnet_connection)
        telnet_layout.addWidget(self.telnet_connect_btn)
        
        telnet_group.setLayout(telnet_layout)
        config_layout.addWidget(telnet_group)
        
        # Statistics
        stats_group = QGroupBox("İstatistikler")
        stats_layout = QVBoxLayout()
        
        self.serial_rx_label = QLabel("Serial RX: 0 bytes")
        self.serial_tx_label = QLabel("Serial TX: 0 bytes")
        self.telnet_rx_label = QLabel("Telnet RX: 0 bytes")
        self.telnet_tx_label = QLabel("Telnet TX: 0 bytes")
        
        stats_layout.addWidget(self.serial_rx_label)
        stats_layout.addWidget(self.serial_tx_label)
        stats_layout.addWidget(self.telnet_rx_label)
        stats_layout.addWidget(self.telnet_tx_label)
        
        self.reset_stats_btn = QPushButton("Sıfırla")
        self.reset_stats_btn.clicked.connect(self.reset_statistics)
        stats_layout.addWidget(self.reset_stats_btn)
        
        stats_group.setLayout(stats_layout)
        config_layout.addWidget(stats_group)
        
        main_layout.addLayout(config_layout)
        
        # Terminal section with splitter
        splitter = QSplitter(Qt.Orientation.Horizontal)
        
        # Incoming data terminal (Telnet -> Serial direction, data coming from Telnet)
        self.incoming_terminal = DataTerminal("📥 Gelen Veri (Telnet → Serial)")
        splitter.addWidget(self.incoming_terminal)
        
        # Outgoing data terminal (Serial -> Telnet direction, data coming from Serial)
        self.outgoing_terminal = DataTerminal("📤 Giden Veri (Serial → Telnet)")
        splitter.addWidget(self.outgoing_terminal)
        
        main_layout.addWidget(splitter, 1)
        
        # Status bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Hazır")
        
        # Statistics counters
        self.serial_rx_bytes = 0
        self.serial_tx_bytes = 0
        self.telnet_rx_bytes = 0
        self.telnet_tx_bytes = 0
        
    def setup_connections(self):
        """Setup signal connections"""
        # Serial signals
        self.serial_worker.data_received.connect(self.on_serial_data_received)
        self.serial_worker.connection_status.connect(self.on_serial_status)
        
        # Telnet signals
        self.telnet_worker.data_received.connect(self.on_telnet_data_received)
        self.telnet_worker.connection_status.connect(self.on_telnet_status)
        
    def refresh_serial_ports(self):
        """Refresh available serial ports"""
        self.port_combo.clear()
        ports = serial.tools.list_ports.comports()
        for port in ports:
            self.port_combo.addItem(f"{port.device} - {port.description}", port.device)
            
    def get_parity(self):
        """Get parity setting"""
        parity_map = {
            'None': serial.PARITY_NONE,
            'Even': serial.PARITY_EVEN,
            'Odd': serial.PARITY_ODD,
            'Mark': serial.PARITY_MARK,
            'Space': serial.PARITY_SPACE
        }
        return parity_map.get(self.parity_combo.currentText(), serial.PARITY_NONE)
        
    def get_stopbits(self):
        """Get stop bits setting"""
        stopbits_map = {
            '1': serial.STOPBITS_ONE,
            '1.5': serial.STOPBITS_ONE_POINT_FIVE,
            '2': serial.STOPBITS_TWO
        }
        return stopbits_map.get(self.stopbits_combo.currentText(), serial.STOPBITS_ONE)
        
    def toggle_serial_connection(self):
        """Toggle serial port connection"""
        if not self.serial_connected:
            port = self.port_combo.currentData()
            if not port:
                QMessageBox.warning(self, "Uyarı", "Lütfen bir port seçin!")
                return
                
            baudrate = int(self.baudrate_combo.currentText())
            bytesize = int(self.databits_combo.currentText())
            parity = self.get_parity()
            stopbits = self.get_stopbits()
            
            self.serial_worker.connect_to_port(port, baudrate, bytesize, parity, stopbits)
        else:
            self.serial_worker.disconnect()
            self.serial_connected = False
            self.serial_connect_btn.setText("Serial Bağlan")
            self.serial_connect_btn.setStyleSheet("background-color: #4CAF50; color: white;")
            self.status_bar.showMessage("Serial bağlantısı kesildi")
            
    def toggle_telnet_connection(self):
        """Toggle telnet connection"""
        if not self.telnet_connected:
            host = self.host_input.text().strip()
            if not host:
                QMessageBox.warning(self, "Uyarı", "Lütfen bir host adresi girin!")
                return
                
            port = self.telnet_port_spin.value()
            self.telnet_worker.connect_to_server(host, port)
        else:
            self.telnet_worker.disconnect()
            self.telnet_connected = False
            self.telnet_connect_btn.setText("Telnet Bağlan")
            self.telnet_connect_btn.setStyleSheet("background-color: #2196F3; color: white;")
            self.status_bar.showMessage("Telnet bağlantısı kesildi")
            
    def on_serial_data_received(self, data: bytes):
        """Handle data received from serial port"""
        self.serial_rx_bytes += len(data)
        self.update_statistics()
        
        # Display in outgoing terminal (Serial -> Telnet)
        self.outgoing_terminal.append_data(data)
        
        # Forward to telnet
        if self.telnet_connected:
            if self.telnet_worker.send_data(data):
                self.telnet_tx_bytes += len(data)
                self.update_statistics()
                
    def on_telnet_data_received(self, data: bytes):
        """Handle data received from telnet"""
        self.telnet_rx_bytes += len(data)
        self.update_statistics()
        
        # Display in incoming terminal (Telnet -> Serial)
        self.incoming_terminal.append_data(data)
        
        # Forward to serial
        if self.serial_connected:
            if self.serial_worker.send_data(data):
                self.serial_tx_bytes += len(data)
                self.update_statistics()
                
    def on_serial_status(self, connected: bool, message: str):
        """Handle serial connection status change"""
        self.serial_connected = connected
        if connected:
            self.serial_connect_btn.setText("Serial Bağlantıyı Kes")
            self.serial_connect_btn.setStyleSheet("background-color: #f44336; color: white;")
        else:
            self.serial_connect_btn.setText("Serial Bağlan")
            self.serial_connect_btn.setStyleSheet("background-color: #4CAF50; color: white;")
        self.status_bar.showMessage(message)
        
    def on_telnet_status(self, connected: bool, message: str):
        """Handle telnet connection status change"""
        self.telnet_connected = connected
        if connected:
            self.telnet_connect_btn.setText("Telnet Bağlantıyı Kes")
            self.telnet_connect_btn.setStyleSheet("background-color: #f44336; color: white;")
        else:
            self.telnet_connect_btn.setText("Telnet Bağlan")
            self.telnet_connect_btn.setStyleSheet("background-color: #2196F3; color: white;")
        self.status_bar.showMessage(message)
        
    def update_statistics(self):
        """Update statistics display"""
        self.serial_rx_label.setText(f"Serial RX: {self.serial_rx_bytes} bytes")
        self.serial_tx_label.setText(f"Serial TX: {self.serial_tx_bytes} bytes")
        self.telnet_rx_label.setText(f"Telnet RX: {self.telnet_rx_bytes} bytes")
        self.telnet_tx_label.setText(f"Telnet TX: {self.telnet_tx_bytes} bytes")
        
    def reset_statistics(self):
        """Reset all statistics counters"""
        self.serial_rx_bytes = 0
        self.serial_tx_bytes = 0
        self.telnet_rx_bytes = 0
        self.telnet_tx_bytes = 0
        self.update_statistics()
        
    def save_config(self):
        """Save configuration to file"""
        config = {
            'serial': {
                'port': self.port_combo.currentData(),
                'baudrate': self.baudrate_combo.currentText(),
                'databits': self.databits_combo.currentText(),
                'parity': self.parity_combo.currentText(),
                'stopbits': self.stopbits_combo.currentText()
            },
            'telnet': {
                'host': self.host_input.text(),
                'port': self.telnet_port_spin.value()
            },
            'display': {
                'incoming_hex': self.incoming_terminal.hex_checkbox.isChecked(),
                'incoming_timestamp': self.incoming_terminal.timestamp_checkbox.isChecked(),
                'outgoing_hex': self.outgoing_terminal.hex_checkbox.isChecked(),
                'outgoing_timestamp': self.outgoing_terminal.timestamp_checkbox.isChecked()
            }
        }
        
        try:
            config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), CONFIG_FILE)
            with open(config_path, 'w', encoding='utf-8') as f:
                json.dump(config, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"Config kaydetme hatası: {e}")
            
    def load_config(self):
        """Load configuration from file"""
        try:
            config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), CONFIG_FILE)
            if os.path.exists(config_path):
                with open(config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                    
                # Serial settings
                serial_config = config.get('serial', {})
                if serial_config.get('baudrate'):
                    self.baudrate_combo.setCurrentText(serial_config['baudrate'])
                if serial_config.get('databits'):
                    self.databits_combo.setCurrentText(serial_config['databits'])
                if serial_config.get('parity'):
                    self.parity_combo.setCurrentText(serial_config['parity'])
                if serial_config.get('stopbits'):
                    self.stopbits_combo.setCurrentText(serial_config['stopbits'])
                    
                # Telnet settings
                telnet_config = config.get('telnet', {})
                if telnet_config.get('host'):
                    self.host_input.setText(telnet_config['host'])
                if telnet_config.get('port'):
                    self.telnet_port_spin.setValue(telnet_config['port'])
                    
                # Display settings
                display_config = config.get('display', {})
                self.incoming_terminal.hex_checkbox.setChecked(display_config.get('incoming_hex', False))
                self.incoming_terminal.timestamp_checkbox.setChecked(display_config.get('incoming_timestamp', True))
                self.outgoing_terminal.hex_checkbox.setChecked(display_config.get('outgoing_hex', False))
                self.outgoing_terminal.timestamp_checkbox.setChecked(display_config.get('outgoing_timestamp', True))
                
        except Exception as e:
            print(f"Config yükleme hatası: {e}")
            
    def closeEvent(self, event):
        """Handle window close event"""
        # Save configuration
        self.save_config()
        
        # Disconnect all connections
        self.serial_worker.disconnect()
        self.telnet_worker.disconnect()
        
        # Wait for threads to finish
        if self.serial_worker.isRunning():
            self.serial_worker.wait(1000)
        if self.telnet_worker.isRunning():
            self.telnet_worker.wait(1000)
            
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    
    # Dark theme
    app.setStyleSheet("""
        QMainWindow, QWidget {
            background-color: #2b2b2b;
            color: #ffffff;
        }
        QGroupBox {
            border: 1px solid #555;
            border-radius: 5px;
            margin-top: 10px;
            padding-top: 10px;
            font-weight: bold;
        }
        QGroupBox::title {
            subcontrol-origin: margin;
            left: 10px;
            padding: 0 5px;
        }
        QLineEdit, QComboBox, QSpinBox {
            background-color: #3c3c3c;
            border: 1px solid #555;
            border-radius: 3px;
            padding: 5px;
            color: #ffffff;
        }
        QPushButton {
            padding: 8px 16px;
            border-radius: 4px;
            font-weight: bold;
        }
        QPushButton:hover {
            opacity: 0.8;
        }
        QCheckBox {
            spacing: 5px;
        }
        QStatusBar {
            background-color: #1e1e1e;
            color: #00ff00;
        }
    """)
    
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
