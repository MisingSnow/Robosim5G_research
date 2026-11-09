import argparse, collections, hashlib, json, math, time
from pathlib import Path
import rclpy
from rclpy.parameter import Parameter
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, qos_profile_sensor_data
from nav_msgs.msg import OccupancyGrid, Odometry
from sensor_msgs.msg import LaserScan
from geometry_msgs.msg import PoseWithCovarianceStamped
from rosgraph_msgs.msg import Clock
from tf2_msgs.msg import TFMessage
from tf2_ros import Buffer, TransformListener
from rclpy.time import Time

def stamp(s): return round(s.sec+s.nanosec/1e9,6)
def pose(p):
    q=p.orientation
    return {'x':round(p.position.x,4),'y':round(p.position.y,4),'yaw':round(math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z)),4)}
p=argparse.ArgumentParser(); p.add_argument('--role'); p.add_argument('--seconds',type=float,default=20); p.add_argument('--output'); a=p.parse_args()
rclpy.init(); n=rclpy.create_node('mapping_diagnostic_'+a.role,parameter_overrides=[Parameter('use_sim_time',value=True)])
state={}; counts=collections.Counter(); history=[]; authorities={}; last_wall={}; received_scans=[]
tf=Buffer(); listener=TransformListener(tf,n)
def cb_map(m):
    counts['map']+=1; last_wall['map']=time.monotonic()
    state['map']={'stamp':stamp(m.header.stamp),'w':m.info.width,'h':m.info.height,'res':m.info.resolution,'origin':pose(m.info.origin),'known':sum(v>=0 for v in m.data),'occupied':sum(v>50 for v in m.data),'hash':hashlib.sha256(bytes(v+1 for v in m.data)).hexdigest()}
def cb_odom(m):
    counts['odom']+=1; last_wall['odom']=time.monotonic(); state['odom']={'stamp':stamp(m.header.stamp),**pose(m.pose.pose),'vx':m.twist.twist.linear.x,'wz':m.twist.twist.angular.z}
def cb_pose(m):
    counts['slam_pose']+=1; last_wall['slam_pose']=time.monotonic(); state['slam_pose']={'stamp':stamp(m.header.stamp),**pose(m.pose.pose)}
def cb_clock(m): counts['clock']+=1; state['clock']=stamp(m.clock)
def cb_scan(m):
    counts['scan']+=1; last_wall['scan']=time.monotonic(); received_scans.append(m)
    if len(received_scans)>10: received_scans.pop(0)
    vals=list(m.ranges); sectors=[]
    for i in range(8):
        part=vals[i*len(vals)//8:(i+1)*len(vals)//8]
        good=[v for v in part if math.isfinite(v) and m.range_min<=v<=m.range_max]
        sectors.append({'valid':len(good),'near':sum(v<0.5 for v in good),'median':sorted(good)[len(good)//2] if good else None})
    state['scan']={'stamp':stamp(m.header.stamp),'frame':m.header.frame_id,'angle_min':m.angle_min,'angle_max':m.angle_max,'range_min':m.range_min,'range_max':m.range_max,'rays':len(vals),'finite':sum(math.isfinite(v) for v in vals),'sectors':sectors}
def cb_tf(m):
    gid='observed'
    for t in m.transforms:
        if t.child_frame_id in ('odom','base_footprint'):
            authorities.setdefault(t.child_frame_id,{})[gid]={'parent':t.header.frame_id,'stamp':stamp(t.header.stamp)}
q=QoSProfile(depth=1,reliability=ReliabilityPolicy.RELIABLE,durability=DurabilityPolicy.TRANSIENT_LOCAL)
subs=[n.create_subscription(OccupancyGrid,'/map',cb_map,q),n.create_subscription(Odometry,'/odom',cb_odom,qos_profile_sensor_data),n.create_subscription(LaserScan,'/scan',cb_scan,qos_profile_sensor_data),n.create_subscription(PoseWithCovarianceStamped,'/pose',cb_pose,qos_profile_sensor_data),n.create_subscription(Clock,'/clock',cb_clock,qos_profile_sensor_data),n.create_subscription(TFMessage,'/tf',cb_tf,qos_profile_sensor_data)]
start=time.monotonic(); last=start-5
while time.monotonic()-start<a.seconds:
    rclpy.spin_once(n,timeout_sec=0.02)
    now=time.monotonic()
    if now-last>=5:
        ts={}
        for target,source in [('odom','base_footprint'),('map','base_footprint'),('map','odom'),('base_footprint','base_scan')]:
            try:
                t=tf.lookup_transform(target,source,Time()); q1=t.transform.rotation
                ts[target+'_'+source]={'stamp':stamp(t.header.stamp),'x':round(t.transform.translation.x,4),'y':round(t.transform.translation.y,4),'yaw':round(math.atan2(2*(q1.w*q1.z+q1.x*q1.y),1-2*(q1.y*q1.y+q1.z*q1.z)),4)}
            except Exception as e: ts[target+'_'+source]={'error':str(e)}
        exact={'available':sum(tf.can_transform('odom',s.header.frame_id,Time.from_msg(s.header.stamp)) for s in received_scans),'samples':len(received_scans)}
        row={'wall_s':round(now-start,2),'counts':dict(counts),'ages':{k:round(now-v,2) for k,v in last_wall.items()},'latest':dict(state),'tf':ts,'scan_tf':exact}
        history.append(row); print(json.dumps(row),flush=True); last=now
result={'role':a.role,'counts':dict(counts),'history':history,'authorities':authorities}
Path(a.output).write_text(json.dumps(result,indent=2)+'\n'); n.destroy_node(); rclpy.shutdown()
