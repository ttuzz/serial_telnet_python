"""
Serial to Telnet Server Application
PyQt6 based application - Telnet SERVER that bridges to serial port
Clients connect to this server, data flows between serial and telnet clients
"""

import sys
import json
import os
import socket
import threading
from datetime import datetime
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGroupBox, QLabel, QLineEdit, QComboBox, QPushButton, QTextEdit,
    QCheckBox, QSpinBox, QSplitter, QStatusBar, QMessageBox, QFrame,
    QListWidget, QListWidgetItem
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt6.QtGui import QFont, QTextCursor, QColor
import serial
import serial.tools.list_ports

# GPIO Control Module
from gpio_control import GPIOController, GPIO_LIB, GPIO_AVAILABLE


CONFIG_FILE = "serial_telnet_server_config.json"


class TelnetServer(QThread):
    """Telnet server thread - accepts client connections"""
    client_connected = pyqtSignal(str, object)  # address, socket
    client_disconnected = pyqtSignal(str)
    data_received = pyqtSignal(str, bytes)  # from_address, data
    server_status = pyqtSignal(bool, str)
    
    def __init__(self):
        super().__init__()
        self.server_socket = None
        self.running = False
        self.host = "0.0.0.0"
        self.port = 23
        self.clients = {}  # {address: socket}
        self.client_threads = {}
        self.lock = threading.Lock()
        
    def start_server(self, host, port):
        self.host = host
        self.port = port
        self.running = True
        self.start()
        
    def run(self):
        try:
            self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.server_socket.bind((self.host, self.port))
            self.server_socket.listen(5)
            self.server_socket.settimeout(1.0)
            
            self.server_status.emit(True, f"Sunucu başlatıldı: {self.host}:{self.port}")
            
            while self.running:
                try:
                    client_socket, address = self.server_socket.accept()
                    addr_str = f"{address[0]}:{address[1]}"
                    
                    with self.lock:
                        self.clients[addr_str] = client_socket
                    
                    self.client_connected.emit(addr_str, client_socket)
                    
                    # Start client handler thread
                    client_thread = threading.Thread(
                        target=self.handle_client,
                        args=(client_socket, addr_str),
                        daemon=True
                    )
                    self.client_threads[addr_str] = client_thread
                    client_thread.start()
                    
                except socket.timeout:
                    continue
                except Exception as e:
                    if self.running:
                        pass  # Ignore errors during normal operation
                        
        except Exception as e:
            self.server_status.emit(False, f"Sunucu hatası: {str(e)}")
            
    def handle_client(self, client_socket, addr_str):
        """Handle individual client connection"""
        client_socket.settimeout(0.5)
        
        while self.running and addr_str in self.clients:
            try:
                data = client_socket.recv(4096)
                if data:
                    self.data_received.emit(addr_str, data)
                else:
                    # Client disconnected
                    break
            except socket.timeout:
                continue
            except Exception:
                break
                
        # Cleanup
        self.disconnect_client(addr_str)
        
    def send_to_client(self, addr_str, data):
        """Send data to specific client"""
        with self.lock:
            if addr_str in self.clients:
                try:
                    self.clients[addr_str].sendall(data)
                    return True
                except Exception:
                    self.disconnect_client(addr_str)
                    return False
        return False
        
    def send_to_all_clients(self, data):
        """Broadcast data to all connected clients"""
        with self.lock:
            disconnected = []
            for addr_str, client_socket in self.clients.items():
                try:
                    client_socket.sendall(data)
                except Exception:
                    disconnected.append(addr_str)
                    
        # Clean up disconnected clients
        for addr_str in disconnected:
            self.disconnect_client(addr_str)
            
        return len(self.clients) - len(disconnected)
        
    def disconnect_client(self, addr_str):
        """Disconnect specific client"""
        with self.lock:
            if addr_str in self.clients:
                try:
                    self.clients[addr_str].close()
                except:
                    pass
                del self.clients[addr_str]
                self.client_disconnected.emit(addr_str)
                
    def stop_server(self):
        """Stop the server and disconnect all clients"""
        self.running = False
        
        # Close all client connections
        with self.lock:
            for addr_str, client_socket in list(self.clients.items()):
                try:
                    client_socket.close()
                except:
                    pass
            self.clients.clear()
            
        # Close server socket
        if self.server_socket:
            try:
                self.server_socket.close()
            except:
                pass
            self.server_socket = None
            
    def get_client_count(self):
        with self.lock:
            return len(self.clients)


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
        
    def append_data(self, data: bytes, source: str = "", is_hex=None):
        """Append data to terminal"""
        if is_hex is None:
            is_hex = self.hex_checkbox.isChecked()
            
        timestamp = ""
        if self.timestamp_checkbox.isChecked():
            timestamp = f"[{datetime.now().strftime('%H:%M:%S.%f')[:-3]}] "
            
        # Store raw data
        self.raw_data_log.append((timestamp, source, data))
        
        # Format display
        if is_hex:
            display_text = ' '.join(f'{b:02X}' for b in data)
        else:
            try:
                display_text = data.decode('utf-8', errors='replace')
            except:
                display_text = data.decode('latin-1', errors='replace')
        
        source_prefix = f"[{source}] " if source else ""
        self.text_display.moveCursor(QTextCursor.MoveOperation.End)
        self.text_display.insertPlainText(f"{timestamp}{source_prefix}{display_text}\n")
        self.text_display.moveCursor(QTextCursor.MoveOperation.End)
        
    def refresh_display(self):
        """Refresh display when hex mode changes"""
        self.text_display.clear()
        is_hex = self.hex_checkbox.isChecked()
        
        for timestamp, source, data in self.raw_data_log:
            if is_hex:
                display_text = ' '.join(f'{b:02X}' for b in data)
            else:
                try:
                    display_text = data.decode('utf-8', errors='replace')
                except:
                    display_text = data.decode('latin-1', errors='replace')
            source_prefix = f"[{source}] " if source else ""
            self.text_display.insertPlainText(f"{timestamp}{source_prefix}{display_text}\n")
        self.text_display.moveCursor(QTextCursor.MoveOperation.End)
        
    def clear_terminal(self):
        """Clear terminal content"""
        self.text_display.clear()
        self.raw_data_log.clear()


class MainWindow(QMainWindow):
    """Main application window"""
    
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Serial ↔ Telnet Server (Sunucu Modu)")
        self.setMinimumSize(1000, 750)
        
        # Workers
        self.serial_worker = SerialWorker()
        self.telnet_server = TelnetServer()
        
        # GPIO Controller
        self.gpio_controller = GPIOController(CONFIG_FILE)
        self.gpio_controller.on_state_change = self.on_gpio_state_change
        
        # Connection state
        self.serial_connected = False
        self.server_running = False
        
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
        
        # Telnet Server Configuration
        telnet_group = QGroupBox("Telnet Sunucu Ayarları")
        telnet_layout = QVBoxLayout()
        
        # Bind Address
        host_layout = QHBoxLayout()
        host_layout.addWidget(QLabel("Dinleme Adresi:"))
        self.host_input = QLineEdit()
        self.host_input.setText("0.0.0.0")
        self.host_input.setPlaceholderText("0.0.0.0 (tüm arayüzler)")
        host_layout.addWidget(self.host_input)
        telnet_layout.addLayout(host_layout)
        
        # Port
        tport_layout = QHBoxLayout()
        tport_layout.addWidget(QLabel("Port:"))
        self.telnet_port_spin = QSpinBox()
        self.telnet_port_spin.setRange(1, 65535)
        self.telnet_port_spin.setValue(2323)  # Default non-privileged port
        tport_layout.addWidget(self.telnet_port_spin)
        telnet_layout.addLayout(tport_layout)
        
        # Server start button
        self.server_start_btn = QPushButton("Sunucuyu Başlat")
        self.server_start_btn.setStyleSheet("background-color: #2196F3; color: white;")
        self.server_start_btn.clicked.connect(self.toggle_server)
        telnet_layout.addWidget(self.server_start_btn)
        
        telnet_group.setLayout(telnet_layout)
        config_layout.addWidget(telnet_group)
        
        # Connected Clients
        clients_group = QGroupBox("Bağlı İstemciler")
        clients_layout = QVBoxLayout()
        
        self.clients_list = QListWidget()
        self.clients_list.setMaximumHeight(100)
        self.clients_list.setStyleSheet("""
            QListWidget {
                background-color: #2a2a2a;
                color: #00ff00;
                border: 1px solid #444;
            }
        """)
        clients_layout.addWidget(self.clients_list)
        
        self.client_count_label = QLabel("Bağlı: 0 istemci")
        clients_layout.addWidget(self.client_count_label)
        
        self.disconnect_client_btn = QPushButton("Seçili İstemciyi Kes")
        self.disconnect_client_btn.clicked.connect(self.disconnect_selected_client)
        clients_layout.addWidget(self.disconnect_client_btn)
        
        clients_group.setLayout(clients_layout)
        config_layout.addWidget(clients_group)
        
        # GPIO Control
        gpio_group = QGroupBox("GPIO Kontrol (Raspberry Pi)")
        gpio_layout = QVBoxLayout()
        
        # GPIO Info label
        gpio_info = f"Kütüphane: {GPIO_LIB}" + (" ✓" if GPIO_AVAILABLE else " (Simülasyon)")
        self.gpio_info_label = QLabel(gpio_info)
        self.gpio_info_label.setStyleSheet("color: #888; font-size: 10px;")
        gpio_layout.addWidget(self.gpio_info_label)
        
        # Boot GPIO checkbox
        boot_layout = QHBoxLayout()
        self.boot_checkbox = QCheckBox("BOOT")
        self.boot_checkbox.setStyleSheet("""
            QCheckBox {
                font-weight: bold;
                color: #FFA500;
            }
            QCheckBox::indicator:checked {
                background-color: #FFA500;
                border: 2px solid #FFA500;
            }
        """)
        self.boot_checkbox.stateChanged.connect(self.on_boot_checkbox_changed)
        boot_layout.addWidget(self.boot_checkbox)
        
        boot_layout.addWidget(QLabel("GPIO:"))
        self.boot_gpio_spin = QSpinBox()
        self.boot_gpio_spin.setRange(0, 27)
        self.boot_gpio_spin.setValue(self.gpio_controller.config["boot_gpio"])
        self.boot_gpio_spin.setMaximumWidth(60)
        self.boot_gpio_spin.valueChanged.connect(self.on_gpio_config_changed)
        boot_layout.addWidget(self.boot_gpio_spin)
        boot_layout.addStretch()
        gpio_layout.addLayout(boot_layout)
        
        # Reset GPIO checkbox
        reset_layout = QHBoxLayout()
        self.reset_checkbox = QCheckBox("RESET")
        self.reset_checkbox.setStyleSheet("""
            QCheckBox {
                font-weight: bold;
                color: #FF4444;
            }
            QCheckBox::indicator:checked {
                background-color: #FF4444;
                border: 2px solid #FF4444;
            }
        """)
        self.reset_checkbox.stateChanged.connect(self.on_reset_checkbox_changed)
        reset_layout.addWidget(self.reset_checkbox)
        
        reset_layout.addWidget(QLabel("GPIO:"))
        self.reset_gpio_spin = QSpinBox()
        self.reset_gpio_spin.setRange(0, 27)
        self.reset_gpio_spin.setValue(self.gpio_controller.config["reset_gpio"])
        self.reset_gpio_spin.setMaximumWidth(60)
        self.reset_gpio_spin.valueChanged.connect(self.on_gpio_config_changed)
        reset_layout.addWidget(self.reset_gpio_spin)
        reset_layout.addStretch()
        gpio_layout.addLayout(reset_layout)
        
        # Pulse buttons
        pulse_layout = QHBoxLayout()
        self.pulse_boot_btn = QPushButton("Boot Pulse")
        self.pulse_boot_btn.setStyleSheet("background-color: #FF8C00; color: white;")
        self.pulse_boot_btn.clicked.connect(lambda: self.gpio_controller.pulse_boot(200))
        pulse_layout.addWidget(self.pulse_boot_btn)
        
        self.pulse_reset_btn = QPushButton("Reset Pulse")
        self.pulse_reset_btn.setStyleSheet("background-color: #DC143C; color: white;")
        self.pulse_reset_btn.clicked.connect(lambda: self.gpio_controller.pulse_reset(200))
        pulse_layout.addWidget(self.pulse_reset_btn)
        gpio_layout.addLayout(pulse_layout)
        
        gpio_group.setLayout(gpio_layout)
        config_layout.addWidget(gpio_group)
        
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
        
        # Incoming data terminal (Telnet clients -> Serial)
        self.incoming_terminal = DataTerminal("📥 Gelen Veri (Telnet İstemcileri → Serial)")
        splitter.addWidget(self.incoming_terminal)
        
        # Outgoing data terminal (Serial -> Telnet clients)
        self.outgoing_terminal = DataTerminal("📤 Giden Veri (Serial → Telnet İstemcileri)")
        splitter.addWidget(self.outgoing_terminal)
        
        main_layout.addWidget(splitter, 1)
        
        # Status bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Hazır - Sunucu modu")
        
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
        
        # Telnet server signals
        self.telnet_server.client_connected.connect(self.on_client_connected)
        self.telnet_server.client_disconnected.connect(self.on_client_disconnected)
        self.telnet_server.data_received.connect(self.on_telnet_data_received)
        self.telnet_server.server_status.connect(self.on_server_status)
        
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
            
    def toggle_server(self):
        """Toggle telnet server"""
        if not self.server_running:
            host = self.host_input.text().strip() or "0.0.0.0"
            port = self.telnet_port_spin.value()
            self.telnet_server.start_server(host, port)
        else:
            self.telnet_server.stop_server()
            self.server_running = False
            self.server_start_btn.setText("Sunucuyu Başlat")
            self.server_start_btn.setStyleSheet("background-color: #2196F3; color: white;")
            self.clients_list.clear()
            self.update_client_count()
            self.status_bar.showMessage("Sunucu durduruldu")
            
    def on_client_connected(self, addr_str, client_socket):
        """Handle new client connection"""
        self.clients_list.addItem(addr_str)
        self.update_client_count()
        self.status_bar.showMessage(f"Yeni istemci bağlandı: {addr_str}")
        
    def on_client_disconnected(self, addr_str):
        """Handle client disconnection"""
        items = self.clients_list.findItems(addr_str, Qt.MatchFlag.MatchExactly)
        for item in items:
            self.clients_list.takeItem(self.clients_list.row(item))
        self.update_client_count()
        self.status_bar.showMessage(f"İstemci ayrıldı: {addr_str}")
        
    def disconnect_selected_client(self):
        """Disconnect selected client from list"""
        current_item = self.clients_list.currentItem()
        if current_item:
            addr_str = current_item.text()
            self.telnet_server.disconnect_client(addr_str)
            
    def update_client_count(self):
        """Update client count label"""
        count = self.clients_list.count()
        self.client_count_label.setText(f"Bağlı: {count} istemci")
            
    def on_serial_data_received(self, data: bytes):
        """Handle data received from serial port"""
        self.serial_rx_bytes += len(data)
        self.update_statistics()
        
        # Display in outgoing terminal (Serial -> Telnet)
        self.outgoing_terminal.append_data(data, "Serial")
        
        # Forward to all telnet clients
        if self.server_running:
            sent_count = self.telnet_server.send_to_all_clients(data)
            if sent_count > 0:
                self.telnet_tx_bytes += len(data) * sent_count
                self.update_statistics()
                
    def on_telnet_data_received(self, addr_str: str, data: bytes):
        """Handle data received from telnet client"""
        self.telnet_rx_bytes += len(data)
        self.update_statistics()
        
        # Display in incoming terminal (Telnet -> Serial)
        self.incoming_terminal.append_data(data, addr_str)
        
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
        
    def on_server_status(self, running: bool, message: str):
        """Handle server status change"""
        self.server_running = running
        if running:
            self.server_start_btn.setText("Sunucuyu Durdur")
            self.server_start_btn.setStyleSheet("background-color: #f44336; color: white;")
        else:
            self.server_start_btn.setText("Sunucuyu Başlat")
            self.server_start_btn.setStyleSheet("background-color: #2196F3; color: white;")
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
        
    def on_boot_checkbox_changed(self, state):
        """Handle Boot checkbox state change"""
        self.gpio_controller.set_boot(state == Qt.CheckState.Checked.value)
        
    def on_reset_checkbox_changed(self, state):
        """Handle Reset checkbox state change"""
        self.gpio_controller.set_reset(state == Qt.CheckState.Checked.value)
        
    def on_gpio_config_changed(self):
        """Handle GPIO pin configuration change"""
        self.gpio_controller.update_config(
            boot_gpio=self.boot_gpio_spin.value(),
            reset_gpio=self.reset_gpio_spin.value()
        )
        
    def on_gpio_state_change(self, pin_name: str, state: bool):
        """Callback when GPIO state changes (from pulse, etc.)"""
        if pin_name == "boot":
            self.boot_checkbox.blockSignals(True)
            self.boot_checkbox.setChecked(state)
            self.boot_checkbox.blockSignals(False)
        elif pin_name == "reset":
            self.reset_checkbox.blockSignals(True)
            self.reset_checkbox.setChecked(state)
            self.reset_checkbox.blockSignals(False)
        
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
            'server': {
                'host': self.host_input.text(),
                'port': self.telnet_port_spin.value()
            },
            'display': {
                'incoming_hex': self.incoming_terminal.hex_checkbox.isChecked(),
                'incoming_timestamp': self.incoming_terminal.timestamp_checkbox.isChecked(),
                'outgoing_hex': self.outgoing_terminal.hex_checkbox.isChecked(),
                'outgoing_timestamp': self.outgoing_terminal.timestamp_checkbox.isChecked()
            },
            'gpio': {
                'boot_gpio': self.boot_gpio_spin.value(),
                'reset_gpio': self.reset_gpio_spin.value(),
                'boot_active_high': self.gpio_controller.config.get('boot_active_high', True),
                'reset_active_high': self.gpio_controller.config.get('reset_active_high', True)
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
                    
                # Server settings
                server_config = config.get('server', {})
                if server_config.get('host'):
                    self.host_input.setText(server_config['host'])
                if server_config.get('port'):
                    self.telnet_port_spin.setValue(server_config['port'])
                    
                # Display settings
                display_config = config.get('display', {})
                self.incoming_terminal.hex_checkbox.setChecked(display_config.get('incoming_hex', False))
                self.incoming_terminal.timestamp_checkbox.setChecked(display_config.get('incoming_timestamp', True))
                self.outgoing_terminal.hex_checkbox.setChecked(display_config.get('outgoing_hex', False))
                self.outgoing_terminal.timestamp_checkbox.setChecked(display_config.get('outgoing_timestamp', True))
                
                # GPIO settings
                gpio_config = config.get('gpio', {})
                if gpio_config.get('boot_gpio'):
                    self.boot_gpio_spin.setValue(gpio_config['boot_gpio'])
                if gpio_config.get('reset_gpio'):
                    self.reset_gpio_spin.setValue(gpio_config['reset_gpio'])
                
        except Exception as e:
            print(f"Config yükleme hatası: {e}")
            
    def closeEvent(self, event):
        """Handle window close event"""
        # Save configuration
        self.save_config()
        
        # Cleanup GPIO
        self.gpio_controller.cleanup()
        
        # Stop server and disconnect serial
        self.telnet_server.stop_server()
        self.serial_worker.disconnect()
        
        # Wait for threads to finish
        if self.serial_worker.isRunning():
            self.serial_worker.wait(1000)
        if self.telnet_server.isRunning():
            self.telnet_server.wait(1000)
            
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
        QListWidget {
            background-color: #2a2a2a;
            border: 1px solid #444;
        }
    """)
    
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
