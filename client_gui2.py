import sys
import numpy as np # ★追加: 統計計算用
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QVBoxLayout, QWidget, QLabel, 
    QPushButton, QHBoxLayout, QGroupBox # ★追加: GUI部品
)
from PyQt5.QtNetwork import QTcpSocket
from PyQt5.QtCore import (
    QTimer, QCoreApplication, QByteArray, QObject, pyqtSignal # ★追加: カスタムシグナル
)
import pyqtgraph as pg
from collections import deque
import traceback

# ===== 設定 =====
HOST = "127.0.0.1"
PORT = 5000
MAX_POINTS = 300  # 表示する直近のデータ数
# =================

# データ処理結果をメインウィンドウに渡すためのカスタムシグナルクラス
class SignalBridge(QObject):
    # (平均, 標準偏差, 最大値, 最小値) のタプルを渡すシグナル
    stats_updated = pyqtSignal(tuple) 
    
# -------------------------------------------------------------

class PlotWidget(pg.PlotWidget):#クラスとデータの管理(専門の技術者)
    """
    pyqtgraphのPlotWidgetを継承したカスタムウィジェット
    """
    def __init__(self, signal_bridge, parent=None):
        super().__init__(parent)
        self.setBackground('w')#グラフの背景を白に
        self.setTitle("Real-time Data #1 (Last 300 points)", color="b", size="12pt")#グラフのタイトル設定
        self.setLabel('left', 'Data #1 Value', units='V')#y軸ラベル設定
        self.setLabel('bottom', 'Order')#x軸ラベル設定
        self.showGrid(x=True, y=True)#グラフのx軸とy軸にグリッド(格子線)を表示
        
        self.x_list = deque(maxlen=MAX_POINTS)#x軸データの格納(データを受信した回数) 
        self.y_list = deque(maxlen=MAX_POINTS)#y軸データの格納(data#1の値)
        self.curve = self.plot(pen=pg.mkPen(color='r', width=2))#折れ線グラフの初期化
        
        # ★追加: SignalBridgeのインスタンスを受け取る
        self.signal_bridge = signal_bridge#データ処理結果をメインウィンドウに渡している

    def update_data(self, data1_value):#ネットワークから抽出され、数値に変換された新しいデータを受け取る。
        """
        新しいデータを受信するたびに呼ばれる
        """
        if data1_value is None:#無効なデータの場合は処理をスキップ
            return

        current_order = 1 if not self.y_list else self.x_list[-1] + 1#x軸値の計算(y_listが空の場合は1、そうでなければ最後のx軸値+1)
        
        self.x_list.append(current_order)#x軸データをdequeに追加(depueはdef__inint__で定義済み)
        self.y_list.append(data1_value)#y軸データをdequeに追加
        
        #リアルタイム統計値の計算とシグナルでの通知
        self._calculate_and_emit_stats()

    def _calculate_and_emit_stats(self):
        """
        現在のデータセットの統計値を計算し、MainWindowに通知する
        """
        if len(self.y_list) == 0:
            stats = (0.0, 0.0, 0.0, 0.0)#データが一つもないときの初期値
        else:
            data_array = np.array(self.y_list)#配列へと変換
            mean = np.mean(data_array)#平均値の計算
            std = np.std(data_array)#標準偏差の計算
            max_val = np.max(data_array)#最大値の計算
            min_val = np.min(data_array)#最小値の計算
            stats = (mean, std, max_val, min_val)#順序を固定し、複数の値を一つのまとまりにするタプルにしている。
            
        # シグナルを発行してMainWindowに統計値を送る
        self.signal_bridge.stats_updated.emit(stats)


    def draw_curve(self):#データを受け取って線を描画する
        """
        QTimerで定期的に呼ばれ、アニメーションを描画する
        """
        # 描画を更新
        self.curve.setData(list(self.x_list), list(self.y_list))

# -------------------------------------------------------------

class MainWindow(QMainWindow):#アプリケーション全体の制御盤と制御の核(会社の社長)
    """
    メインウィンドウとソケット通信を管理するクラス
    """
    def __init__(self):#すべての接続とGUI部品の初期化
        super().__init__()
        self.setWindowTitle("TCP Data Visualization Client (client_gui.py)")
        
        # データと統計を連携するためのブリッジ
        self.signal_bridge = SignalBridge()
        self.signal_bridge.stats_updated.connect(self._update_stats_display)
        
        self.is_paused = False # 一時停止状態フラグ

        # 1. GUIの骨格を作る
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        self.layout = QVBoxLayout(central_widget)
        
        # --- ステータスと制御パネル ---
        control_panel = QHBoxLayout()
        
        self.status_label = QLabel("Status: 接続失敗")
        control_panel.addWidget(self.status_label)
        
        #一時停止/再開ボタン
        self.pause_button = QPushButton("一時停止")
        self.pause_button.clicked.connect(self._toggle_pause)
        control_panel.addWidget(self.pause_button)
        
        self.layout.addLayout(control_panel)
        
        # --- 統計情報表示エリア ---
        stats_group = QGroupBox("リアルタイム統計 (直近300点)")
        stats_layout = QHBoxLayout(stats_group)
        
        self.mean_label = QLabel("平均: --")
        self.std_label = QLabel("標準偏差: --")
        self.max_label = QLabel("最大値: --")
        self.min_label = QLabel("最小値: --")
        
        stats_layout.addWidget(self.mean_label)
        stats_layout.addWidget(self.std_label)
        stats_layout.addWidget(self.max_label)
        stats_layout.addWidget(self.min_label)
        
        self.layout.addWidget(stats_group)
        
        # --- グラフウィジェット ---
        self.plot_widget = PlotWidget(self.signal_bridge) # ★修正: シグナルブリッジを渡す
        self.layout.addWidget(self.plot_widget)

        # QTcpSocketの初期化
        self.sock = QTcpSocket(self)
        self.buffer = QByteArray()
        
        # 接続シグナルとスロットの接続
        self.sock.connected.connect(self._connected)
        # ★重要: readyReadシグナルは最初は接続しておく
        self.sock.readyRead.connect(self._read_data) 
        self.sock.disconnected.connect(self._disconnected)
        self.sock.errorOccurred.connect(self._error_occurred)
        
        # アニメーション用タイマー
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.plot_widget.draw_curve)
        self.timer.start(50) 

        # 接続開始
        self.sock.connectToHost(HOST, PORT)
        self.status_label.setText(f"Status: Connecting to {HOST}:{PORT}...")

    # --- グラフ描画データ処理 (統計値) ---

    def _update_stats_display(self, stats_tuple):
        """
        PlotWidgetから送られた統計値を使ってGUIのラベルを更新する
        """
        mean, std, max_val, min_val = stats_tuple
        self.mean_label.setText(f"平均: {mean:.0f}")
        self.std_label.setText(f"標準偏差: {std:.2f}")
        self.max_label.setText(f"最大値: {max_val:.0f}")
        self.min_label.setText(f"最小値: {min_val:.0f}")

    # --- 制御機能 (一時停止/再開) ---

    def _toggle_pause(self):
        """
        一時停止/再開ボタンが押されたときの処理
        """
        if self.is_paused:
            # 再開: readyReadシグナルを再接続する
            self.sock.readyRead.connect(self._read_data)
            self.pause_button.setText("一時停止")
            self.status_label.setText("Status: CONNECTED (Resumed)")
            self.is_paused = False
        else:
            # 一時停止: readyReadシグナルを切断する
            self.sock.readyRead.disconnect(self._read_data)
            self.pause_button.setText("再開")
            self.status_label.setText("Status: CONNECTED (Paused)")
            self.is_paused = True

    # --- ソケットシグナル処理 ---

    def _connected(self):#接続確立時に呼ばれる
        self.status_label.setText("Status: CONNECTED")
        self.pause_button.setEnabled(True) # 接続成功でボタンを有効化
        print("[Client] Connected to server.")

    def _disconnected(self):#切断時に呼ばれる
        self.status_label.setText("Status: DISCONNECTED")
        self.pause_button.setEnabled(False) # 切断でボタンを無効化
        print("[Client] Disconnected from server.")

    def _error_occurred(self, error):#エラー発生時に呼ばれる
        error_message = f"Error: {self.sock.errorString()}"
        self.status_label.setText(f"Status: ERROR ({error_message})")
        self.pause_button.setEnabled(False) # エラーでボタンを無効化
        print(f"[Client] Socket Error: {error_message}")
        self.sock.close()

    def _read_data(self):#改行を消してデータを解析し、PlotWidgetに渡す
        """
        データが受信されたときに呼ばれ、バッファリングと解析を行う
        """
        self.buffer.append(self.sock.readAll())#受信データをバッファに追加
        lines = self.buffer.split(b'\n')
        self.buffer = lines.pop()
        
        for line_bytes in lines:#バッファから完全な行を取り出して処理
            try:
                line = line_bytes.data().decode('utf-8')
                data1_str = line.strip().split(",")[0]
                data1_value = float(data1_str)
                
                # 5. orderとdata#1を配列(deque)に積む
                self.plot_widget.update_data(data1_value)
                
            except Exception:
                pass 

# --- main処理 ---

if __name__ == "__main__":
    try:
        app = QCoreApplication.instance()
        if app is None:
            app = QApplication(sys.argv)
            
        main_window = MainWindow()
        main_window.show()
        
        sys.exit(app.exec_())
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
        sys.exit(1)
