def apply231(session,p):
   import math
   import ansys.fluent.core as pf
   if pf.__version__!='0.37.0' or not any(x in str(session.get_fluent_version()) for x in ('23.1','2023 R1')):
    raise ValueError('expected 23.1 with PyFluent 0.37.0')
   def verify(test,message):
    if not test:raise ValueError(message)
   def near(a,b):
    verify(math.isclose(a,b,rel_tol=1e-8),'boundary readback')
   setup=session.settings.setup
   audit={}
   bc=setup.boundary_conditions
   inlet=bc.velocity_inlet['inlet']
   for setting in (inlet.vmag.value,inlet.t.value,bc.wall['heater'].q.value):
    verify(callable(setting.get_state) and callable(setting.set_state),'legacy settings unavailable')
   inlet.vmag.value.set_state(p['velocity_m_s'])
   inlet.t.value.set_state(p['inlet_k'])
   heater=bc.wall['heater']
   heater.q.value.set_state(p['bottom_w_m2'])
   audit.update(speed=inlet.vmag.value(),Tin=inlet.t.value(),heater_mode=heater.thermal_bc(),
                contact=[bc.wall[n].thermal_bc() for n in ('contact','contact-shadow')])
   near(heater.q.value(),p['bottom_w_m2'])
   near(audit['speed'],p['velocity_m_s'])
   near(audit['Tin'],p['inlet_k'])
   verify(audit['contact']==['Coupled','Coupled'] and audit['heater_mode']=='Heat Flux','CHT')
   audit['heater']=heater.q.value()
   return audit
