import { AnimatePresence, motion } from 'framer-motion'
import { useMemo, useState } from 'react'
import { useCart } from '../3d/cartStore'
import { useScene } from '../3d/sceneStore'
import { Interactive3DCard } from '../components/Interactive3DCard'
import { EmptyState, ErrorState } from '../components/ErrorState'
import { useCafeData } from '../database/cafeStore'
import { formatInr, optimizedImageUrl, spiceLabel } from '../lib/format'
import { PageTransition, rise, stagger } from '../transitions/PageTransition'
import type { Dish } from '../types'

export function MenuPage() {
  const { dishes, categories, loading, error, load } = useCafeData()
  const [category, setCategory] = useState<string>('all')
  const selected = useScene((s) => s.selectedDishId)
  const setSelectedDish = useScene((s) => s.setSelectedDish)
  const add = useCart((s) => s.add)

  const visible = useMemo(() => {
    return dishes.filter((dish) => (category === 'all' ? true : dish.category_id === category))
  }, [category, dishes])

  const selectedDish = dishes.find((dish) => dish.id === selected) ?? null

  return (
    <PageTransition section={`menu-${category}`}>
      <section className="section-stage">
        <p className="kicker">The counter</p>
        <h1 className="display">Menu</h1>
        <p className="lede">Cards hang in the room at different depths. Choose a plate and it will come toward you.</p>
        {error ? (
          <ErrorState
            title="The kitchen ledger is unreachable"
            message={error}
            actionLabel="Try again"
            onAction={() => void load()}
          />
        ) : null}
        <div className="category-pills">
          <button className={category === 'all' ? 'on' : ''} type="button" onClick={() => setCategory('all')}>
            All
          </button>
          {categories.map((item) => (
            <button
              key={item.id}
              className={category === item.id ? 'on' : ''}
              type="button"
              onClick={() => setCategory(item.id)}
            >
              {item.name}
            </button>
          ))}
        </div>
        {!loading && !error && visible.length === 0 ? (
          <EmptyState title="The menu is still being written" message="No dishes are published yet. The room stays open." />
        ) : (
          <motion.div className="card-grid" variants={stagger} initial="hidden" animate="show">
            <AnimatePresence mode="popLayout">
              {visible.map((dish, index) => (
                <motion.div
                  key={dish.id}
                  variants={rise}
                  layout
                  exit={{ opacity: 0, z: -100, filter: 'blur(8px)' }}
                  style={{ transform: `translateZ(${(index % 3) * 18}px)` }}
                >
                  <Interactive3DCard className="food-card" onClick={() => setSelectedDish(dish.id)}>
                    {optimizedImageUrl(dish.image_url, 700) ? (
                      <img src={optimizedImageUrl(dish.image_url, 700) ?? ''} alt={dish.name} />
                    ) : (
                      <div style={{ height: 180, background: 'rgba(201,168,108,0.12)' }} />
                    )}
                    <div className="body">
                      <h3>{dish.name}</h3>
                      <div className="price">{formatInr(Number(dish.price))}</div>
                      <div className="badges">
                        <span className="badge">{dish.is_veg ? 'Veg' : 'Non-veg'}</span>
                        {dish.is_bestseller ? <span className="badge">Bestseller</span> : null}
                        {dish.is_new ? <span className="badge">New</span> : null}
                        {!dish.is_available ? <span className="badge">Unavailable</span> : null}
                      </div>
                    </div>
                  </Interactive3DCard>
                </motion.div>
              ))}
            </AnimatePresence>
          </motion.div>
        )}
        <AnimatePresence>
          {selectedDish ? (
            <DishDetail
              dish={selectedDish}
              onClose={() => setSelectedDish(null)}
              onAdd={() => {
                add({
                  dishId: selectedDish.id,
                  name: selectedDish.name,
                  price: Number(selectedDish.price),
                  imageUrl: selectedDish.image_url,
                })
              }}
            />
          ) : null}
        </AnimatePresence>
      </section>
    </PageTransition>
  )
}

function DishDetail({ dish, onClose, onAdd }: { dish: Dish; onClose: () => void; onAdd: () => void }) {
  return (
    <>
      <motion.div className="detail-veil" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
      <motion.aside
        className="detail-panel glass"
        initial={{ opacity: 0, z: -180, x: 40, filter: 'blur(12px)' }}
        animate={{ opacity: 1, z: 60, x: 0, filter: 'blur(0px)' }}
        exit={{ opacity: 0, z: 80, filter: 'blur(8px)' }}
        transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
      >
        {optimizedImageUrl(dish.image_url, 900) ? (
          <img src={optimizedImageUrl(dish.image_url, 900) ?? ''} alt={dish.name} style={{ borderRadius: 18, height: 210, objectFit: 'cover', width: '100%' }} />
        ) : null}
        <p className="kicker" style={{ marginTop: '1rem' }}>
          {dish.is_available ? 'From the pass' : 'Not tonight'}
        </p>
        <h2 style={{ margin: '0 0 0.3rem' }}>{dish.name}</h2>
        <div className="price">{formatInr(Number(dish.price))}</div>
        <p className="lede">{dish.description}</p>
        <div className="badges">
          <span className="badge">{dish.is_veg ? 'Veg' : 'Non-veg'}</span>
          <span className="badge">{spiceLabel(dish.spice_level)}</span>
          <span className="badge">{dish.prep_time_minutes} min</span>
          {dish.calories ? <span className="badge">{dish.calories} kcal</span> : null}
          {dish.is_bestseller ? <span className="badge">Bestseller</span> : null}
          {dish.is_new ? <span className="badge">New</span> : null}
        </div>
        {dish.ingredients?.length ? <p className="lede">Ingredients: {dish.ingredients.join(', ')}</p> : null}
        <div className="row">
          <button className="btn solid" type="button" onClick={onAdd} disabled={!dish.is_available}>
            Add to table
          </button>
          <button className="btn" type="button" onClick={onClose}>
            Step back
          </button>
        </div>
      </motion.aside>
    </>
  )
}
