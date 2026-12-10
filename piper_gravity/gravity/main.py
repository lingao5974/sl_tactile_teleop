#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import time
import numpy as np
from piper_sdk import *
from piper_pinocchio import PiperPinocchio
from scipy.spatial.transform import Rotation as R


def main():
    # 定义机械臂模型的URDF文件路径，根据末端执行器的安装情况修改
    urdf_path = "piper_description/urdf/piper_description.urdf"
    # urdf_path = "piper_description/urdf/piper_no_gripper_description.urdf"
    # urdf_path = "piper_description/urdf/piper_description_with_teach.urdf"

    # 初始化逆运动学求解器（用于重力补偿计算）
    pin = PiperPinocchio(urdf_path)

    # 控制频率
    control_frequency = 200.0

    # 关节力矩修正比例（根据实际情况调整）
    ratio = [0.25, 0.25, 0.25, 1.25, 1.25, 1.25]

    # 初始化机械臂接口
    piper = C_PiperInterface_V2(can_name="can_left")
    piper.ConnectPort()
    piper.EnablePiper()
    time.sleep(0.1)
    
    # 获取当前关节角度
    joint_angles = np.array([getattr(piper.GetArmHighSpdInfoMsgs(), f"motor_{i}").pos / 1e3 for i in range(1, 7)])

    # 计算世界坐标系到基座坐标系的旋转矩阵
    roll, pitch, yaw = 0, 0, 0
    R_world_base = R.from_euler('xyz', [roll, pitch, yaw], degrees=True).as_matrix()

    print("开始重力补偿控制循环...")
    
    try:
        while True:
            start_time = time.time()

            # 获取当前关节角度和速度
            joint_angles = np.array([getattr(piper.GetArmHighSpdInfoMsgs(), f"motor_{i}").pos / 1e3 for i in range(1, 7)])
            print(f"当前关节角度: {joint_angles}")
            joint_velocities = np.array([getattr(piper.GetArmHighSpdInfoMsgs(), f"motor_{i}").motor_speed / 1e3 for i in range(1, 7)])
            print(f"当前关节速度: {joint_velocities}")
            
            # 计算重力补偿扭矩
            gravity_torque = pin.gravity_compensation(joint_angles, joint_velocities, R_world_base)
            print(f"当前关节力矩:{gravity_torque}")

            # 应用重力补偿扭矩
            try: 
                for joint_id in range(1, 7):
                    joint_idx = joint_id - 1
                    actual_torque = ratio[joint_idx] * gravity_torque[joint_idx]
                    piper.MotionCtrl_2(0x01, 0x04, 0, 0xAD)
                    actual_torque = max(min(actual_torque, 18), -18)
                    print("id:",joint_id)
                    print("actual:",actual_torque)
                    piper.JointMitCtrl(joint_id, 0, 0, 0, 0, actual_torque) 
                piper.GripperCtrl(gripper_code = 0x00)

                # for joint_id in range(1, 7):
                #     joint_idx = joint_id - 1
                #     actual_torque = ratio[joint_idx] * gravity_torque[joint_idx]
                #     # piper.MotionCtrl_2(0x01, 0x04, 0, 0xAD)
                #     actual_torque = max(min(actual_torque, 18), -18)
                #     piper.JointMitCtrl(joint_id, 1.0, 0, 1.0, 0, actual_torque) 
            except Exception as e:
                print(f"应用重力补偿失败: {e}")
            
            # 控制频率
            t = 1.0 / control_frequency
            elapsed_time = time.time() - start_time
            if elapsed_time < t:
                time.sleep(t - elapsed_time)
            else:
                print(f"警告：控制循环超时 {elapsed_time:.3f}s > {t:.3f}s")
                
    except KeyboardInterrupt:
        print("\n用户中断，停止重力补偿")
        for joint_id in range(1, 7):
            try:
                piper.JointMitCtrl(joint_id, joint_angles[joint_id - 1], 0, 30, 0.8, 0)
            except:
                pass
        
    except Exception as e:
        print(f"程序运行出错: {e}")
        for joint_id in range(1, 7):
            try:
                piper.JointMitCtrl(joint_id, joint_angles[joint_id - 1], 0, 30, 0.8, 0)
            except:
                pass


if __name__ == "__main__":

    main()
