use zenoh_buffers::{writer::HasWriter};
use zenoh_codec::{WCodec, Zenoh080};
use zenoh_protocol::{network::*, transport::*, scouting::*, zenoh::*};
fn hex(b:&[u8])->String{b.iter().map(|x|format!("{:02x}",x)).collect()}
fn data(b:&mut PushBody){match b{PushBody::Put(p)=>{let _=p;}PushBody::Del(_)=>{}}}
fn main(){
  let c=Zenoh080::new();
  let n:usize=std::env::args().nth(1).unwrap().parse().unwrap();
  let mut k=0;
  while k<n{
    let mut m=NetworkMessage::rand();
    match &mut m.body{
      NetworkBody::Push(p)=>{p.ext_tstamp=None;p.ext_nodeid=Default::default();p.ext_ts_stack=None;data(&mut p.payload);}
      NetworkBody::Request(p)=>{p.ext_tstamp=None;p.ext_nodeid=Default::default();p.ext_ts_stack=None;}
      NetworkBody::Response(p)=>{p.ext_tstamp=None;p.ext_ts_stack=None;}
      NetworkBody::ResponseFinal(p)=>{p.ext_tstamp=None;}
      NetworkBody::Declare(p)=>{p.ext_qos=declare::ext::QoSType::DECLARE;p.ext_tstamp=None;p.ext_nodeid=Default::default();}
      NetworkBody::Interest(p)=>{p.ext_qos=interest::ext::QoSType::INTEREST;p.ext_tstamp=None;p.ext_nodeid=Default::default();}
      _=>continue,
    }
    let mut b=vec![];
    let mut w=b.writer();
    if c.write(&mut w,&m).is_err(){continue}
    if b.len()>3000{continue}
    println!("N {}",hex(&b));k+=1;
  }
  k=0;
  while k<n/4{
    let mut m=TransportMessage::rand(); let l=std::time::Duration::from_millis(if rand::random(){10000}else{(rand::random::<u32>()>>4) as u64}); if let TransportBody::OpenSyn(o)=&mut m.body{o.lease=l} if let TransportBody::OpenAck(o)=&mut m.body{o.lease=l}
    if let TransportBody::Fragment(f)=&m.body{ if u8::from_str_radix(&"0",10).is_ok() && { let z: zenoh_protocol::common::ZExtZ64<{fragment::ext::QoS::ID}> = f.ext_qos.into(); z.value>7 }{continue} } let t=match &m.body{TransportBody::InitSyn(_)|TransportBody::InitAck(_)|TransportBody::OpenSyn(_)|TransportBody::OpenAck(_)|TransportBody::Close(_)|TransportBody::KeepAlive(_)|TransportBody::Fragment(_)=>true,_=>false};
    if !t{continue}
    let mut b=vec![];let mut w=b.writer();
    if c.write(&mut w,&m).is_err()||b.len()>3000{continue}
    println!("T {}",hex(&b));k+=1;
  }
  k=0;
  while k<n/8{
    let m=ScoutingMessage::rand();
    let mut b=vec![];let mut w=b.writer();
    if c.write(&mut w,&m).is_err()||b.len()>3000{continue}
    println!("S {}",hex(&b));k+=1;
  }
}
